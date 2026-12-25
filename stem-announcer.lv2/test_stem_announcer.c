/*
 * Host test for the Stem Announcer LV2 plugin. It links the plugin C source
 * directly, drives the LV2 descriptor entry points with the real bundled WAV
 * clips in clips/, and compares the audio outputs against those clips.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "lv2/lv2plug.in/ns/lv2core/lv2.h"

#define RATE 44100.0
#define RATE48 48000.0
#define BLOCK 4096
#define TOL 1e-5f

extern const LV2_Descriptor *lv2_descriptor(uint32_t index);

typedef struct {
    const LV2_Descriptor *desc;
    LV2_Handle handle;
    float run;
    float gate_bass;
    float gate_drums;
    float gate_vocals;
    float volume;
    float out_l[BLOCK];
    float out_r[BLOCK];
} Rig;

typedef struct {
    float *samples;
    uint32_t frames;
    double rate;
} Reference;

static int failures;
static int checks;

static void
check_true(int condition, const char *what)
{
    checks++;
    if (!condition) {
        failures++;
        printf("FAIL: %s\n", what);
    }
}

static uint16_t
le16(const unsigned char *bytes)
{
    return (uint16_t)(bytes[0] | ((uint16_t)bytes[1] << 8));
}

static uint32_t
le32(const unsigned char *bytes)
{
    return (uint32_t)bytes[0] | ((uint32_t)bytes[1] << 8) |
           ((uint32_t)bytes[2] << 16) | ((uint32_t)bytes[3] << 24);
}

static int
load_reference(Reference *ref, int state)
{
    char path[128];
    FILE *file;
    unsigned char header[12];
    unsigned char chunk[8];
    unsigned char fmt[16];
    uint16_t channels = 0;
    uint32_t rate = 0;
    int have_fmt = 0;
    int written;

    memset(ref, 0, sizeof(*ref));
    written = snprintf(path, sizeof(path), "clips/state%d.wav", state);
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
        uint32_t size = le32(chunk + 4);
        if (memcmp(chunk, "fmt ", 4) == 0) {
            if (size < sizeof(fmt) || fread(fmt, 1, sizeof(fmt), file) != sizeof(fmt)) {
                fclose(file);
                return 0;
            }
            channels = le16(fmt + 2);
            rate = le32(fmt + 4);
            have_fmt = 1;
            if (size > sizeof(fmt) && fseek(file, (long)(size - sizeof(fmt) + (size & 1u)), SEEK_CUR) != 0) {
                fclose(file);
                return 0;
            }
        } else if (memcmp(chunk, "data", 4) == 0) {
            uint32_t frame_bytes = (uint32_t)channels * 2u;
            uint32_t frames = size / frame_bytes;
            unsigned char *raw;
            uint32_t i;

            if (!have_fmt || channels < 1 || channels > 2 || rate == 0 || frames == 0) {
                fclose(file);
                return 0;
            }
            raw = (unsigned char *)malloc((size_t)frames * frame_bytes);
            ref->samples = (float *)malloc((size_t)frames * sizeof(float));
            if (raw == NULL || ref->samples == NULL) {
                free(raw);
                free(ref->samples);
                ref->samples = NULL;
                fclose(file);
                return 0;
            }
            if (fread(raw, 1, (size_t)frames * frame_bytes, file) != (size_t)frames * frame_bytes) {
                free(raw);
                free(ref->samples);
                ref->samples = NULL;
                fclose(file);
                return 0;
            }
            for (i = 0; i < frames; i++) {
                const unsigned char *at = raw + (size_t)i * frame_bytes;
                int16_t left = (int16_t)le16(at);
                if (channels == 2) {
                    int16_t right = (int16_t)le16(at + 2);
                    ref->samples[i] = ((float)left + (float)right) / (2.0f * 32768.0f);
                } else {
                    ref->samples[i] = (float)left / 32768.0f;
                }
            }
            ref->frames = frames;
            ref->rate = (double)rate;
            free(raw);
            fclose(file);
            return 1;
        } else {
            if (fseek(file, (long)size + (long)(size & 1u), SEEK_CUR) != 0) {
                fclose(file);
                return 0;
            }
        }
    }
    fclose(file);
    return 0;
}

static void
free_reference(Reference *ref)
{
    free(ref->samples);
    ref->samples = NULL;
    ref->frames = 0;
}

static int
rig_init_at(Rig *rig, double rate, const char *bundle_path)
{
    memset(rig, 0, sizeof(*rig));
    rig->desc = lv2_descriptor(0);
    check_true(rig->desc != NULL, "descriptor 0 exists");
    check_true(lv2_descriptor(1) == NULL, "descriptor 1 is NULL");
    if (rig->desc == NULL) {
        return 0;
    }
    check_true(strcmp(rig->desc->URI, "urn:mogul:stem-announcer") == 0,
               "plugin URI is urn:mogul:stem-announcer");
    rig->handle = rig->desc->instantiate(rig->desc, rate, bundle_path, NULL);
    check_true(rig->handle != NULL, "plugin instantiate returns a handle");
    if (rig->handle == NULL) {
        return 0;
    }
    rig->volume = 100.0f;
    rig->desc->connect_port(rig->handle, 0, &rig->run);
    rig->desc->connect_port(rig->handle, 1, &rig->gate_bass);
    rig->desc->connect_port(rig->handle, 2, &rig->gate_drums);
    rig->desc->connect_port(rig->handle, 3, &rig->gate_vocals);
    rig->desc->connect_port(rig->handle, 4, &rig->volume);
    rig->desc->connect_port(rig->handle, 5, rig->out_l);
    rig->desc->connect_port(rig->handle, 6, rig->out_r);
    rig->desc->activate(rig->handle);
    return 1;
}

static int
rig_init(Rig *rig, double rate)
{
    return rig_init_at(rig, rate, ".");
}

static void
rig_set_state(Rig *rig, int state)
{
    int bits = state == 0 ? 0 : 8 - state;
    rig->run = state == 0 ? 0.0f : 1.0f;
    rig->gate_bass = (bits & 4) ? 1.0f : 0.0f;
    rig->gate_drums = (bits & 2) ? 1.0f : 0.0f;
    rig->gate_vocals = (bits & 1) ? 1.0f : 0.0f;
}

static void
rig_run(Rig *rig, uint32_t n_samples)
{
    while (n_samples > 0) {
        uint32_t chunk = n_samples > BLOCK ? BLOCK : n_samples;
        rig->desc->run(rig->handle, chunk);
        n_samples -= chunk;
    }
}

static void
rig_free(Rig *rig)
{
    if (rig->handle != NULL && rig->desc != NULL) {
        rig->desc->cleanup(rig->handle);
    }
}

/*
 * Find where the output starts playing reference clip at a given gain. Before
 * the clip starts the plugin writes silence, so a match across real speech
 * samples identifies the exact trigger sample.
 */
static int
find_clip_start(const float *buffer, uint32_t length, const Reference *ref,
                float gain, uint32_t compare_len, uint32_t max_start, uint32_t *start_out)
{
    uint32_t start;
    uint32_t j;

    if (compare_len > ref->frames || compare_len > length) {
        return 0;
    }
    for (start = 0; start + compare_len <= length && start <= max_start; start++) {
        int match = 1;
        for (j = 0; j < compare_len; j++) {
            float expected = ref->samples[j] * gain;
            if (fabsf(buffer[start + j] - expected) > TOL) {
                match = 0;
                break;
            }
        }
        if (match) {
            *start_out = start;
            return 1;
        }
    }
    return 0;
}

static void
check_outputs_match(Rig *rig, uint32_t length, const Reference *ref, float gain,
                    uint32_t start, uint32_t compare_len, const char *label)
{
    uint32_t j;
    int stereo_ok = 1;
    int audio_ok = 1;

    for (j = 0; j < length; j++) {
        if (rig->out_l[j] != rig->out_r[j]) {
            stereo_ok = 0;
            break;
        }
    }
    check_true(stereo_ok, label);
    for (j = 0; j < compare_len; j++) {
        if (fabsf(rig->out_l[start + j] - ref->samples[j] * gain) > TOL) {
            audio_ok = 0;
            break;
        }
    }
    checks++;
    if (!audio_ok) {
        failures++;
        printf("FAIL: %s audio does not match clip from sample %u\n", label, (unsigned)start);
    }
}

static void
test_descriptor_and_clip_requirement(void)
{
    const LV2_Descriptor *desc = lv2_descriptor(0);
    LV2_Handle handle;

    check_true(desc != NULL, "descriptor exists");
    check_true(strcmp(desc->URI, "urn:mogul:stem-announcer") == 0,
               "URI is urn:mogul:stem-announcer");
    handle = desc->instantiate(desc, RATE, "no-such-bundle-dir", NULL);
    check_true(handle == NULL, "instantiate refuses a bundle without the eight clips");
    handle = desc->instantiate(desc, RATE, ".", NULL);
    check_true(handle != NULL, "instantiate loads the bundled clips");
    if (handle != NULL) {
        desc->cleanup(handle);
    }
}

static void
test_first_block_is_silent(void)
{
    Rig rig;
    uint32_t i;
    int all_zero = 1;

    if (!rig_init(&rig, RATE)) {
        return;
    }
    rig_set_state(&rig, 0);
    rig_run(&rig, BLOCK);
    for (i = 0; i < BLOCK; i++) {
        if (rig.out_l[i] != 0.0f || rig.out_r[i] != 0.0f) {
            all_zero = 0;
            break;
        }
    }
    check_true(all_zero, "first block after activation records state 000 without announcing it");
    rig_free(&rig);
}

static void
test_state_change_within_ten_ms(void)
{
    Rig rig;
    Reference ref1;
    uint32_t start = 0;
    uint32_t stable_samples = (uint32_t)(RATE * 0.001 + 0.5);

    if (!rig_init(&rig, RATE) || !load_reference(&ref1, 1)) {
        check_true(0, "loaded clip state1");
        return;
    }
    rig_set_state(&rig, 0);
    rig_run(&rig, 64);
    check_true(rig.out_l[63] == 0.0f, "parked state 000 stays silent");

    rig_set_state(&rig, 1);
    rig_run(&rig, BLOCK);
    check_true(find_clip_start(rig.out_l, BLOCK, &ref1, 1.0f, 2000, 500, &start),
               "state 000 to 111 starts the state 1 clip");
    check_true(start <= (uint32_t)(RATE * 0.010),
               "state 1 clip starts within 10 ms of the CV change");
    check_true(start >= stable_samples - 1,
               "state 1 clip waits through the about-1 ms debounce");
    if (start + 2000 <= BLOCK) {
        check_outputs_match(&rig, BLOCK, &ref1, 1.0f, start, 2000,
                            "stereo outputs match clip state1");
    }
    printf("state-change: state 1 clip starts at sample %u (%.2f ms)\n",
           (unsigned)start, (double)start * 1000.0 / RATE);
    free_reference(&ref1);
    rig_free(&rig);
}

static void
test_all_eight_states_and_retrigger(void)
{
    static const int sequence[] = { 1, 2, 3, 4, 5, 6, 7, 0 };
    Rig rig;
    unsigned int index;

    if (!rig_init(&rig, RATE)) {
        return;
    }
    rig_set_state(&rig, 0);
    rig_run(&rig, 64);
    for (index = 0; index < sizeof(sequence) / sizeof(sequence[0]); index++) {
        int state = sequence[index];
        Reference ref;
        uint32_t start = 0;
        char label[96];

        if (!load_reference(&ref, state)) {
            check_true(0, "loaded reference clip");
            continue;
        }
        rig_set_state(&rig, state);
        rig_run(&rig, BLOCK);
        snprintf(label, sizeof(label), "state %d plays clip %d on both outputs", state, state);
        check_true(find_clip_start(rig.out_l, BLOCK, &ref, 1.0f, 2000, 500, &start),
                   label);
        if (start + 2000 <= BLOCK) {
            check_outputs_match(&rig, BLOCK, &ref, 1.0f, start, 2000, label);
        }
        free_reference(&ref);
    }

    {
        Reference ref1;
        Reference ref5;
        uint32_t start = 0;
        if (load_reference(&ref1, 1) && load_reference(&ref5, 5)) {
            rig_set_state(&rig, 0);
            rig_run(&rig, 64);
            rig_set_state(&rig, 1);
            rig_run(&rig, 10000);
            rig_set_state(&rig, 5);
            rig_run(&rig, BLOCK);
            check_true(find_clip_start(rig.out_l, BLOCK, &ref5, 1.0f, 2000, 500, &start),
                       "a new state stops the playing clip and restarts clip state5");
            if (start + 2000 <= BLOCK) {
                check_outputs_match(&rig, BLOCK, &ref5, 1.0f, start, 2000,
                                    "retriggered clip state5 audio");
            }
        }
        free_reference(&ref1);
        free_reference(&ref5);
    }
    rig_free(&rig);
}

static void
test_plays_once_then_silence(void)
{
    Rig rig;
    Reference ref0;
    uint32_t start = 0;
    uint32_t played;
    uint32_t silent = 1;
    uint32_t i;

    if (!rig_init(&rig, RATE) || !load_reference(&ref0, 0)) {
        check_true(0, "loaded clip state0");
        return;
    }
    rig_set_state(&rig, 0);
    rig_run(&rig, 64);
    /* Move to state 7 and back to state 0 so the short state 0 clip plays. */
    rig_set_state(&rig, 7);
    rig_run(&rig, 64);
    rig_set_state(&rig, 0);
    rig_run(&rig, BLOCK);
    check_true(find_clip_start(rig.out_l, BLOCK, &ref0, 1.0f, 2000, 500, &start),
               "state 0 clip plays after leaving playing state");
    played = BLOCK - start;
    if (played > ref0.frames) {
        played = ref0.frames;
    }
    while (played < ref0.frames) {
        uint32_t chunk = ref0.frames - played;
        if (chunk > BLOCK) {
            chunk = BLOCK;
        }
        rig_run(&rig, chunk);
        played += chunk;
    }
    rig_run(&rig, 1024);
    for (i = 0; i < 1024; i++) {
        if (rig.out_l[i] != 0.0f || rig.out_r[i] != 0.0f) {
            silent = 0;
            break;
        }
    }
    check_true(silent, "clip plays once and then outputs silence");
    free_reference(&ref0);
    rig_free(&rig);
}

static void
test_volume_and_clamp(void)
{
    Rig rig;
    Reference ref5;
    uint32_t start = 0;

    if (!rig_init(&rig, RATE) || !load_reference(&ref5, 5)) {
        check_true(0, "loaded clip state5");
        return;
    }
    rig.volume = 50.0f;
    rig_set_state(&rig, 0);
    rig_run(&rig, 64);
    rig_set_state(&rig, 5);
    rig_run(&rig, BLOCK);
    check_true(find_clip_start(rig.out_l, BLOCK, &ref5, 0.5f, 2000, 500, &start),
               "Volume 50 scales the clip to half level");
    if (start + 2000 <= BLOCK) {
        check_outputs_match(&rig, BLOCK, &ref5, 0.5f, start, 2000,
                            "Volume 50 audio on both outputs");
    }

    rig.volume = 150.0f;
    rig_set_state(&rig, 0);
    rig_run(&rig, 64);
    rig_set_state(&rig, 5);
    rig_run(&rig, BLOCK);
    check_true(find_clip_start(rig.out_l, BLOCK, &ref5, 1.0f, 2000, 500, &start),
               "Volume above 100 clamps to full scale");

    rig.volume = -10.0f;
    rig_set_state(&rig, 0);
    rig_run(&rig, 64);
    rig_set_state(&rig, 5);
    rig_run(&rig, BLOCK);
    {
        int silent = 1;
        uint32_t i;
        for (i = 0; i < BLOCK; i++) {
            if (rig.out_l[i] != 0.0f || rig.out_r[i] != 0.0f) {
                silent = 0;
                break;
            }
        }
        check_true(silent, "negative Volume clamps to silence");
    }
    free_reference(&ref5);
    rig_free(&rig);
}

static void
test_one_sample_transient_and_debounce_reset(void)
{
    Rig rig;
    Reference ref3;
    uint32_t stable_samples = (uint32_t)(RATE * 0.001 + 0.5);
    uint32_t transient_length = stable_samples - 4;
    uint32_t total = transient_length + 200 + 2000;
    float *collected;
    uint32_t i;
    uint32_t start = 0;
    uint32_t expected_start = transient_length + stable_samples - 1;

    if (!rig_init(&rig, RATE) || !load_reference(&ref3, 3)) {
        check_true(0, "loaded clip state3");
        return;
    }
    collected = (float *)calloc(total, sizeof(float));
    if (collected == NULL) {
        check_true(0, "allocated transient output buffer");
        free_reference(&ref3);
        rig_free(&rig);
        return;
    }
    /* Baseline state 2 (110), then a sub-debounce transient state 4 (100),
     * then the real target state 3 (101). */
    rig_set_state(&rig, 2);
    rig_run(&rig, 64);
    rig_set_state(&rig, 4);
    for (i = 0; i < transient_length; i++) {
        rig_run(&rig, 1);
        collected[i] = rig.out_l[0];
    }
    rig_set_state(&rig, 3);
    for (i = transient_length; i < total; i++) {
        rig_run(&rig, 1);
        collected[i] = rig.out_l[0];
    }
    check_true(find_clip_start(collected, total, &ref3, 1.0f, 2000, 1000, &start),
               "state 3 clip plays after the transient and debounce");
    check_true(start + 1 >= expected_start && start <= expected_start + 1,
               "transient does not announce and state 3 waits a fresh about-1 ms");
    if (start + 2000 <= total) {
        int audio_ok = 1;
        for (i = 0; i < 2000; i++) {
            if (fabsf(collected[start + i] - ref3.samples[i]) > TOL) {
                audio_ok = 0;
                break;
            }
        }
        check_true(audio_ok, "debounced state 3 clip audio matches state3.wav");
    }
    printf("transient: %u-sample transient ignored; state 3 clip starts at sample %u (expected %u)\n",
           (unsigned)transient_length, (unsigned)start, (unsigned)expected_start);
    free(collected);
    free_reference(&ref3);
    rig_free(&rig);
}

static void
test_resamples_to_host_rate(void)
{
    Rig rig;
    Reference ref1;
    uint32_t start = 0;
    uint32_t total_samples;
    uint32_t done = 0;
    int match = 1;
    uint32_t i;

    if (!rig_init(&rig, RATE48) || !load_reference(&ref1, 1)) {
        check_true(0, "loaded clip state1 for 48 kHz");
        return;
    }
    rig_set_state(&rig, 0);
    rig_run(&rig, 64);
    rig_set_state(&rig, 1);
    rig_run(&rig, BLOCK);
    check_true(find_clip_start(rig.out_l, BLOCK, &ref1, 1.0f, 2000, 500, &start) == 0,
               "48 kHz output differs from the un-resampled 44.1 kHz clip samples");
    /* Compare against linear interpolation at 44.1/48 increment. */
    {
        double increment = ref1.rate / RATE48;
        uint32_t limit = 2000;
        uint32_t found;
        match = 0;
        for (found = 0; found <= 500; found++) {
            int good = 1;
            for (i = 0; i < limit; i++) {
                double pos = i * increment;
                uint32_t idx = (uint32_t)pos;
                float frac = (float)(pos - idx);
                float a = ref1.samples[idx];
                float b = idx + 1 < ref1.frames ? ref1.samples[idx + 1] : a;
                float expected = a + (b - a) * frac;
                if (fabsf(rig.out_l[found + i] - expected) > TOL) {
                    good = 0;
                    break;
                }
            }
            if (good) {
                start = found;
                match = 1;
                break;
            }
        }
    }
    check_true(match, "48 kHz outputs linearly resample the clip");
    total_samples = start + (uint32_t)ceil(ref1.frames / (ref1.rate / RATE48));
    done = BLOCK;
    while (done < total_samples) {
        uint32_t chunk = total_samples - done < BLOCK ? total_samples - done : BLOCK;
        rig_run(&rig, chunk);
        done += chunk;
    }
    rig_run(&rig, 1024);
    {
        int silent = 1;
        for (i = 0; i < 1024; i++) {
            if (rig.out_l[i] != 0.0f) {
                silent = 0;
                break;
            }
        }
        check_true(silent, "48 kHz playback ends at the resampled clip length");
    }
    free_reference(&ref1);
    rig_free(&rig);
}

int
main(void)
{
    test_descriptor_and_clip_requirement();
    test_first_block_is_silent();
    test_state_change_within_ten_ms();
    test_all_eight_states_and_retrigger();
    test_plays_once_then_silence();
    test_volume_and_clamp();
    test_one_sample_transient_and_debounce_reset();
    test_resamples_to_host_rate();

    printf("test_stem_announcer: %d checks, %d failures\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
