/*
 * Stem Announcer LV2 audio plugin.
 *
 * Reads the Stem Cycler run and three stem gate CVs as 0..1 control inputs.
 * Run low means state 000; run high decodes the gates bass (MSB), drums and
 * vocals (LSB) into states 1..7. A new state plays the matching pre-rendered
 * WAV clip once, stopping any clip already playing, and duplicates it to both
 * audio outputs. The first block after activation records the current state
 * without playing a clip, so loading a parked board stays silent. A candidate
 * state must hold for about 1 ms before it announces, skipping any one-sample
 * transient while two gate ramps cross 0.5.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "lv2/lv2plug.in/ns/lv2core/lv2.h"

#define ANNOUNCER_URI "urn:mogul:stem-announcer"

enum {
    PORT_RUN = 0,
    PORT_GATE_BASS = 1,
    PORT_GATE_DRUMS = 2,
    PORT_GATE_VOCALS = 3,
    PORT_VOLUME = 4,
    PORT_OUT_L = 5,
    PORT_OUT_R = 6
};

#define STATE_COUNT 8
#define GATE_COUNT 3
#define CV_THRESHOLD 0.5f
#define STABLE_SECONDS 0.001
#define FALLBACK_RATE 48000.0
#define VOLUME_MAX 100.0f

enum {
    GATE_BASS = 0,
    GATE_DRUMS = 1,
    GATE_VOCALS = 2
};

typedef struct {
    float *samples;
    uint32_t frames;
    double rate;
} Clip;

typedef struct {
    float *run;
    float *gate[GATE_COUNT];
    float *volume;
    float *out_l;
    float *out_r;
    Clip clips[STATE_COUNT];
    double sample_rate;
    uint32_t stable_samples;
    int stable_state;
    int pending_state;
    uint32_t pending_count;
    int playing;
    int playing_state;
    double position;
} Announcer;

static uint16_t
read_u16(const unsigned char *bytes)
{
    return (uint16_t)(bytes[0] | ((uint16_t)bytes[1] << 8));
}

static uint32_t
read_u32(const unsigned char *bytes)
{
    return (uint32_t)bytes[0] | ((uint32_t)bytes[1] << 8) |
           ((uint32_t)bytes[2] << 16) | ((uint32_t)bytes[3] << 24);
}

static int
load_clip(Clip *clip, const char *bundle_path, int state)
{
    char path[4096];
    const char *base = (bundle_path != NULL && bundle_path[0] != '\0') ? bundle_path : ".";
    FILE *file;
    unsigned char header[12];
    unsigned char chunk[8];
    unsigned char fmt[40];
    int have_fmt = 0;
    uint16_t format = 0;
    uint16_t channels = 0;
    uint16_t bits = 0;
    uint32_t rate = 0;
    int written;

    written = snprintf(path, sizeof(path), "%s/clips/state%d.wav", base, state);
    if (written < 0 || (size_t)written >= sizeof(path)) {
        return 0;
    }
    file = fopen(path, "rb");
    if (file == NULL) {
        return 0;
    }
    if (fread(header, 1, sizeof(header), file) != sizeof(header) ||
        memcmp(header, "RIFF", 4) != 0 || memcmp(header + 8, "WAVE", 4) != 0) {
        fclose(file);
        return 0;
    }

    while (fread(chunk, 1, sizeof(chunk), file) == sizeof(chunk)) {
        uint32_t size = read_u32(chunk + 4);

        if (memcmp(chunk, "fmt ", 4) == 0) {
            size_t take = size < sizeof(fmt) ? (size_t)size : sizeof(fmt);
            if (size < 16 || fread(fmt, 1, take, file) != take) {
                fclose(file);
                return 0;
            }
            format = read_u16(fmt);
            channels = read_u16(fmt + 2);
            rate = read_u32(fmt + 4);
            bits = read_u16(fmt + 14);
            have_fmt = 1;
            if (size > take) {
                long skip = (long)(size - take) + (long)(size & 1u);
                if (fseek(file, skip, SEEK_CUR) != 0) {
                    fclose(file);
                    return 0;
                }
            } else if ((size & 1u) != 0 && fseek(file, 1, SEEK_CUR) != 0) {
                fclose(file);
                return 0;
            }
        } else if (memcmp(chunk, "data", 4) == 0) {
            uint32_t frame_bytes;
            uint32_t frames;
            unsigned char *raw;
            uint32_t frame;
            float *samples;

            if (!have_fmt || format != 1 || bits != 16 || channels < 1 || channels > 2 ||
                rate == 0) {
                fclose(file);
                return 0;
            }
            frame_bytes = (uint32_t)channels * 2u;
            frames = size / frame_bytes;
            if (frames == 0) {
                fclose(file);
                return 0;
            }
            raw = (unsigned char *)malloc((size_t)frames * frame_bytes);
            samples = (float *)malloc((size_t)frames * sizeof(float));
            if (raw == NULL || samples == NULL) {
                free(raw);
                free(samples);
                fclose(file);
                return 0;
            }
            if (fread(raw, 1, (size_t)frames * frame_bytes, file) !=
                (size_t)frames * frame_bytes) {
                free(raw);
                free(samples);
                fclose(file);
                return 0;
            }
            for (frame = 0; frame < frames; frame++) {
                const unsigned char *at = raw + (size_t)frame * frame_bytes;
                int16_t left = (int16_t)read_u16(at);
                if (channels == 2) {
                    int16_t right = (int16_t)read_u16(at + 2);
                    samples[frame] = ((float)left + (float)right) / (2.0f * 32768.0f);
                } else {
                    samples[frame] = (float)left / 32768.0f;
                }
            }
            free(raw);
            fclose(file);
            clip->samples = samples;
            clip->frames = frames;
            clip->rate = (double)rate;
            return 1;
        } else {
            long skip = (long)size + (long)(size & 1u);
            if (fseek(file, skip, SEEK_CUR) != 0) {
                fclose(file);
                return 0;
            }
        }
    }
    fclose(file);
    return 0;
}

static void
free_clips(Announcer *self)
{
    int i;

    for (i = 0; i < STATE_COUNT; i++) {
        free(self->clips[i].samples);
        self->clips[i].samples = NULL;
        self->clips[i].frames = 0;
    }
}

static int
decode_state(float run_value, const float gates[GATE_COUNT])
{
    int bits = 0;

    if (!(run_value > CV_THRESHOLD)) {
        return 0;
    }
    if (gates[GATE_BASS] > CV_THRESHOLD) {
        bits |= 4;
    }
    if (gates[GATE_DRUMS] > CV_THRESHOLD) {
        bits |= 2;
    }
    if (gates[GATE_VOCALS] > CV_THRESHOLD) {
        bits |= 1;
    }
    return bits == 0 ? 0 : STATE_COUNT - bits;
}

static void
start_clip(Announcer *self, int state)
{
    self->playing_state = state;
    self->position = 0.0;
    self->playing = (state >= 0 && state < STATE_COUNT &&
                     self->clips[state].samples != NULL &&
                     self->clips[state].frames > 0);
}

static LV2_Handle
instantiate(const LV2_Descriptor *descriptor,
            double sample_rate,
            const char *bundle_path,
            const LV2_Feature *const *features)
{
    Announcer *self;
    double stable;
    int state;

    (void)descriptor;
    (void)features;

    self = (Announcer *)calloc(1, sizeof(Announcer));
    if (self == NULL) {
        return NULL;
    }
    self->sample_rate = (sample_rate > 0.0 && sample_rate < 1.0e7) ? sample_rate : FALLBACK_RATE;
    stable = self->sample_rate * STABLE_SECONDS + 0.5;
    if (stable < 1.0) {
        stable = 1.0;
    }
    self->stable_samples = (uint32_t)stable;
    self->stable_state = -1;
    self->pending_state = -1;
    self->playing_state = -1;
    for (state = 0; state < STATE_COUNT; state++) {
        if (!load_clip(&self->clips[state], bundle_path, state)) {
            free_clips(self);
            free(self);
            return NULL;
        }
    }
    return (LV2_Handle)self;
}

static void
connect_port(LV2_Handle instance, uint32_t port, void *data)
{
    Announcer *self = (Announcer *)instance;

    switch ((int)port) {
    case PORT_RUN:
        self->run = (float *)data;
        break;
    case PORT_GATE_BASS:
        self->gate[GATE_BASS] = (float *)data;
        break;
    case PORT_GATE_DRUMS:
        self->gate[GATE_DRUMS] = (float *)data;
        break;
    case PORT_GATE_VOCALS:
        self->gate[GATE_VOCALS] = (float *)data;
        break;
    case PORT_VOLUME:
        self->volume = (float *)data;
        break;
    case PORT_OUT_L:
        self->out_l = (float *)data;
        break;
    case PORT_OUT_R:
        self->out_r = (float *)data;
        break;
    default:
        break;
    }
}

static void
activate(LV2_Handle instance)
{
    Announcer *self = (Announcer *)instance;

    if (self == NULL) {
        return;
    }
    self->stable_state = -1;
    self->pending_state = -1;
    self->pending_count = 0;
    self->playing = 0;
    self->playing_state = -1;
    self->position = 0.0;
}

static void
run(LV2_Handle instance, uint32_t n_samples)
{
    Announcer *self = (Announcer *)instance;
    float gates[GATE_COUNT];
    float run_value;
    float volume;
    float gain;
    int decoded;
    uint32_t i;

    if (self == NULL || n_samples == 0) {
        return;
    }
    if (self->out_l == NULL && self->out_r == NULL) {
        return;
    }
    run_value = self->run != NULL ? *self->run : 0.0f;
    gates[GATE_BASS] = self->gate[GATE_BASS] != NULL ? *self->gate[GATE_BASS] : 0.0f;
    gates[GATE_DRUMS] = self->gate[GATE_DRUMS] != NULL ? *self->gate[GATE_DRUMS] : 0.0f;
    gates[GATE_VOCALS] = self->gate[GATE_VOCALS] != NULL ? *self->gate[GATE_VOCALS] : 0.0f;
    volume = self->volume != NULL ? *self->volume : VOLUME_MAX;
    if (!(volume > 0.0f)) {
        volume = 0.0f;
    } else if (volume > VOLUME_MAX) {
        volume = VOLUME_MAX;
    }
    gain = volume / VOLUME_MAX;
    decoded = decode_state(run_value, gates);

    if (self->stable_state < 0) {
        self->stable_state = decoded;
        self->pending_state = decoded;
        self->pending_count = 0;
    }

    for (i = 0; i < n_samples; i++) {
        float sample = 0.0f;

        if (decoded != self->stable_state) {
            if (decoded == self->pending_state) {
                if (self->pending_count < UINT32_MAX) {
                    self->pending_count++;
                }
            } else {
                self->pending_state = decoded;
                self->pending_count = 1;
            }
            if (self->pending_count >= self->stable_samples) {
                self->stable_state = decoded;
                self->pending_state = decoded;
                self->pending_count = 0;
                start_clip(self, decoded);
            }
        } else {
            self->pending_state = decoded;
            self->pending_count = 0;
        }

        if (self->playing) {
            Clip *clip = &self->clips[self->playing_state];
            double position = self->position;
            if (position >= (double)clip->frames) {
                self->playing = 0;
            } else {
                uint32_t index = (uint32_t)position;
                float fraction = (float)(position - (double)index);
                float first = clip->samples[index];
                float second = (index + 1 < clip->frames) ? clip->samples[index + 1] : first;
                sample = first + (second - first) * fraction;
                self->position = position + clip->rate / self->sample_rate;
            }
        }

        sample *= gain;
        if (self->out_l != NULL) {
            self->out_l[i] = sample;
        }
        if (self->out_r != NULL) {
            self->out_r[i] = sample;
        }
    }
}

static void
deactivate(LV2_Handle instance)
{
    (void)instance;
}

static void
cleanup(LV2_Handle instance)
{
    Announcer *self = (Announcer *)instance;

    if (self == NULL) {
        return;
    }
    free_clips(self);
    free(self);
}

static const void *
extension_data(const char *uri)
{
    (void)uri;
    return NULL;
}

static const LV2_Descriptor descriptor = {
    ANNOUNCER_URI,
    instantiate,
    connect_port,
    activate,
    run,
    deactivate,
    cleanup,
    extension_data
};

LV2_SYMBOL_EXPORT
const LV2_Descriptor *
lv2_descriptor(uint32_t index)
{
    return index == 0 ? &descriptor : NULL;
}
