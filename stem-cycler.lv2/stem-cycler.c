/*
 * Stem Cycler LV2 control plugin.
 *
 * One footswitch edge on next advances one state through 000, 111, 110, 101,
 * 100, 011, 010, 001 and back to 000. Bits are bass (MSB), drums and vocals
 * (LSB). Flip Bass, Flip Drums and Flip Vocals toggle that stem's bit in the
 * current state on any change between low and high: a value at or above 0.75
 * or at or below 0.25 toggles the bit once, whether the control rose or fell,
 * and the 0.5 default (neutral) never toggles. A host such as mod-host resets
 * a trigger port to its default after one block, so a pulse of either level
 * toggles once and the reset clears the edge; a host that holds the port
 * toggles on each change instead. The state output reports the current state
 * index 0 to 7. State 0 holds the click run 0 V, click seek 10 V, stem run
 * 0 V, stem seek 10 V and all three gates 10 V. Playing states hold run 10 V
 * and seek 0 V for the click player at once and hold the stem run at 0 V for
 * the per-snapshot pre-roll seconds; after that lead-in the stem run rises to
 * 10 V and the stem seek rises from 0 V to 10 V together so the full stems
 * start at their loop point in one sample. Gates set each stem to 10 V when
 * on and 0 V when off. Gate changes ramp over about 15 ms; run and seek
 * change at once except for the release of the stems at the end of pre-roll.
 * Click Loop is the loaded snapshot's click loop start percent; Click Loop CV
 * outputs that value times 0.1 V in every state so the CV map keeps the click
 * loop point steady when Audio File Plus reloads its file.
 */
#include <stdint.h>
#include <stdlib.h>

#include "lv2/lv2plug.in/ns/lv2core/lv2.h"

#define STEM_CYCLER_URI "urn:mogul:stem-cycler"

enum {
    PORT_NEXT = 0,
    PORT_TAG = 1,
    PORT_RUN = 2,
    PORT_SEEK = 3,
    PORT_GATE_BASS = 4,
    PORT_GATE_DRUMS = 5,
    PORT_GATE_VOCALS = 6,
    PORT_FLIP_BASS = 7,
    PORT_FLIP_DRUMS = 8,
    PORT_FLIP_VOCALS = 9,
    PORT_STATE = 10,
    PORT_PRE_ROLL = 11,
    PORT_STEM_RUN = 12,
    PORT_STEM_SEEK = 13,
    PORT_SNAPSHOT = 14,
    PORT_CLICK_LOOP = 15,
    PORT_CLICK_LOOP_CV = 16
};

#define STATE_COUNT 8
#define GATE_COUNT 3
#define CV_HIGH 10.0f
#define RAMP_SECONDS 0.015
/* Short hold after a snapshot switch while playing so mod-host's quiet-period
 * CV reassert finishes before the click restarts at frame zero. */
#define SETTLE_SECONDS 0.5
#define FALLBACK_RATE 48000.0
/* The flips rest at their TTL default 0.5, which classifies as neutral. */
#define FLIP_NEUTRAL 0.5f

enum {
    EDGE_NEUTRAL = 0,
    EDGE_LOW = 1,
    EDGE_HIGH = 2
};

/* Bits per state: 0=000, 1=111, 2=110, 3=101, 4=100, 5=011, 6=010, 7=001. */
static const int STATE_BITS[STATE_COUNT] = { 0, 7, 6, 5, 4, 3, 2, 1 };
static const int GATE_MASKS[GATE_COUNT] = { 4, 2, 1 };

typedef struct {
    float *next;
    float *tag;
    float *run;
    float *seek;
    float *gate[GATE_COUNT];
    float *flip[GATE_COUNT];
    float *state_out;
    float *pre_roll;
    float *stem_run;
    float *stem_seek;
    float *snapshot;
    float *click_loop;
    float *click_loop_cv;
    uint32_t ramp_samples;
    double sample_rate;
    uint64_t pre_roll_left;
    uint64_t settle_left;
    int state;
    int last_tag;
    int last_snapshot;
    int edge;
    int flip_edge[GATE_COUNT];
    float gate_value[GATE_COUNT];
    float gate_target[GATE_COUNT];
    float gate_step[GATE_COUNT];
    uint32_t gate_left[GATE_COUNT];
} StemCycler;

static void
set_state(StemCycler *self, int state)
{
    int i;
    int was_playing = self->state != 0;

    self->state = state;
    if (state == 0) {
        self->pre_roll_left = 0;
        self->settle_left = 0;
        for (i = 0; i < GATE_COUNT; i++) {
            self->gate_value[i] = CV_HIGH;
            self->gate_target[i] = CV_HIGH;
            self->gate_step[i] = 0.0f;
            self->gate_left[i] = 0;
        }
        return;
    }

    /* The pre-roll starts only when the state leaves 000; changes among the
     * playing mixes keep the current lead-in countdown and stem release. */
    if (!was_playing) {
        double seconds = self->pre_roll != NULL ? (double)*self->pre_roll : 0.0;
        self->settle_left = 0;
        if (!(seconds > 0.0)) {
            self->pre_roll_left = 0;
        } else {
            self->pre_roll_left = (uint64_t)(seconds * self->sample_rate + 0.5);
        }
    }

    for (i = 0; i < GATE_COUNT; i++) {
        float target = (STATE_BITS[state] & GATE_MASKS[i]) ? CV_HIGH : 0.0f;
        self->gate_target[i] = target;
        if (self->gate_value[i] == target) {
            self->gate_step[i] = 0.0f;
            self->gate_left[i] = 0;
        } else {
            self->gate_step[i] = (target - self->gate_value[i]) / (float)self->ramp_samples;
            self->gate_left[i] = self->ramp_samples;
        }
    }
}

static int
classify_edge(float value)
{
    if (value <= 0.25f) {
        return EDGE_LOW;
    }
    if (value >= 0.75f) {
        return EDGE_HIGH;
    }
    return EDGE_NEUTRAL;
}

static int
state_from_bits(int bits)
{
    return bits == 0 ? 0 : STATE_COUNT - bits;
}

static void
toggle_bit(StemCycler *self, int mask)
{
    set_state(self, state_from_bits(STATE_BITS[self->state] ^ mask));
}

static LV2_Handle
instantiate(const LV2_Descriptor *descriptor,
            double sample_rate,
            const char *bundle_path,
            const LV2_Feature *const *features)
{
    StemCycler *self;
    double ramp_samples;
    int i;

    (void)descriptor;
    (void)bundle_path;
    (void)features;

    self = (StemCycler *)calloc(1, sizeof(StemCycler));
    if (self == NULL) {
        return NULL;
    }

    if (sample_rate > 0.0 && sample_rate < 1.0e7) {
        ramp_samples = sample_rate * RAMP_SECONDS + 0.5;
    } else {
        ramp_samples = FALLBACK_RATE * RAMP_SECONDS + 0.5;
    }
    if (ramp_samples < 1.0) {
        ramp_samples = 1.0;
    }
    self->ramp_samples = (uint32_t)ramp_samples;
    self->sample_rate = (sample_rate > 0.0 && sample_rate < 1.0e7) ? sample_rate : FALLBACK_RATE;
    self->pre_roll_left = 0;
    self->settle_left = 0;
    self->state = 0;
    self->last_tag = 0;
    self->last_snapshot = 0;
    self->edge = EDGE_NEUTRAL;
    for (i = 0; i < GATE_COUNT; i++) {
        self->gate_value[i] = CV_HIGH;
        self->gate_target[i] = CV_HIGH;
        self->flip_edge[i] = EDGE_NEUTRAL;
    }
    return (LV2_Handle)self;
}

static void
connect_port(LV2_Handle instance, uint32_t port, void *data)
{
    StemCycler *self = (StemCycler *)instance;

    switch ((int)port) {
    case PORT_NEXT:
        self->next = (float *)data;
        break;
    case PORT_TAG:
        self->tag = (float *)data;
        break;
    case PORT_RUN:
        self->run = (float *)data;
        break;
    case PORT_SEEK:
        self->seek = (float *)data;
        break;
    case PORT_GATE_BASS:
        self->gate[0] = (float *)data;
        break;
    case PORT_GATE_DRUMS:
        self->gate[1] = (float *)data;
        break;
    case PORT_GATE_VOCALS:
        self->gate[2] = (float *)data;
        break;
    case PORT_FLIP_BASS:
        self->flip[0] = (float *)data;
        break;
    case PORT_FLIP_DRUMS:
        self->flip[1] = (float *)data;
        break;
    case PORT_FLIP_VOCALS:
        self->flip[2] = (float *)data;
        break;
    case PORT_STATE:
        self->state_out = (float *)data;
        break;
    case PORT_PRE_ROLL:
        self->pre_roll = (float *)data;
        break;
    case PORT_STEM_RUN:
        self->stem_run = (float *)data;
        break;
    case PORT_STEM_SEEK:
        self->stem_seek = (float *)data;
        break;
    case PORT_SNAPSHOT:
        self->snapshot = (float *)data;
        break;
    case PORT_CLICK_LOOP:
        self->click_loop = (float *)data;
        break;
    case PORT_CLICK_LOOP_CV:
        self->click_loop_cv = (float *)data;
        break;
    default:
        break;
    }
}

static void
activate(LV2_Handle instance)
{
    (void)instance;
}

static void
run(LV2_Handle instance, uint32_t n_samples)
{
    StemCycler *self = (StemCycler *)instance;
    float next_value;
    float tag_value;
    int tag;
    int tag_changed;
    float snapshot_value;
    int snapshot;
    int snapshot_changed;
    int was_playing;
    int settling_block = 0;
    int edge;
    float flip_value;
    float click_loop_level;
    int flip;
    float run_level;
    float seek_level;
    uint32_t i;
    int g;

    if (self == NULL || self->run == NULL || self->seek == NULL ||
        self->gate[0] == NULL || self->gate[1] == NULL || self->gate[2] == NULL) {
        return;
    }

    next_value = self->next != NULL ? *self->next : 0.5f;
    tag_value = self->tag != NULL ? *self->tag : (float)self->last_tag;
    tag = (int)(tag_value + 0.5f);
    if (tag < 0) {
        tag = 0;
    } else if (tag > 127) {
        tag = 127;
    }
    tag_changed = tag != self->last_tag;
    if (tag_changed) {
        self->last_tag = tag;
        set_state(self, 0);
    }

    was_playing = self->state != 0;
    edge = classify_edge(next_value);
    if (edge == EDGE_NEUTRAL) {
        self->edge = EDGE_NEUTRAL;
    } else if (self->edge != edge) {
        self->edge = edge;
        /* The tag reset owns this block; still record the level so holding
         * the switch through the tag change does not advance later. */
        if (!tag_changed) {
            set_state(self, (self->state + 1) % STATE_COUNT);
        }
    }

    /* Both On and Off toggle: a flip acts on any change between low and high,
     * and neutral only clears the edge. mod-host resets a trigger port to its
     * 0.5 default after the block that carries it, so one pulse of either
     * level flips the stem once and the reset prepares the next pulse. */
    for (g = 0; g < GATE_COUNT; g++) {
        flip_value = self->flip[g] != NULL ? *self->flip[g] : FLIP_NEUTRAL;
        flip = classify_edge(flip_value);
        if (flip == EDGE_NEUTRAL) {
            self->flip_edge[g] = EDGE_NEUTRAL;
        } else if (flip != self->flip_edge[g]) {
            self->flip_edge[g] = flip;
            /* As with next, the tag reset records the edge without acting. */
            if (!tag_changed) {
                toggle_bit(self, GATE_MASKS[g]);
            }
        }
    }

    snapshot_value = self->snapshot != NULL ? *self->snapshot : (float)self->last_snapshot;
    snapshot = (int)(snapshot_value + 0.5f);
    if (snapshot < 0) {
        snapshot = 0;
    } else if (snapshot > 127) {
        snapshot = 127;
    }
    snapshot_changed = snapshot != self->last_snapshot;
    if (snapshot_changed) {
        self->last_snapshot = snapshot;
        /* A snapshot switch on this song keeps the current mix, but starts
         * the new section with its pre-roll: hold everything off for a short
         * settle window so mod-host's pending CV reassert cannot rewind the
         * click after it starts. A tag reset already parked the state. */
        if (!tag_changed && was_playing && self->state != 0) {
            self->settle_left = (uint64_t)(self->sample_rate * SETTLE_SECONDS + 0.5);
            self->pre_roll_left = 0;
        }
    }

    if (self->state_out != NULL) {
        *self->state_out = (float)self->state;
    }

    click_loop_level = 0.0f;
    if (self->click_loop != NULL) {
        click_loop_level = *self->click_loop;
        if (click_loop_level < 0.0f) {
            click_loop_level = 0.0f;
        } else if (click_loop_level > 100.0f) {
            click_loop_level = 100.0f;
        }
    }
    if (self->click_loop_cv != NULL) {
        float loop_volts = click_loop_level * 0.1f;
        for (i = 0; i < n_samples; i++) {
            self->click_loop_cv[i] = loop_volts;
        }
    }

    run_level = self->state == 0 ? 0.0f : CV_HIGH;
    seek_level = self->state == 0 ? CV_HIGH : 0.0f;

    if (self->state != 0 && self->settle_left > 0) {
        /* Hold the whole block, then hand over to the pre-roll at the next
         * block boundary so the click starts cleanly after the settle. */
        if (self->settle_left > n_samples) {
            self->settle_left -= n_samples;
        } else {
            double seconds = self->pre_roll != NULL ? (double)*self->pre_roll : 0.0;
            self->settle_left = 0;
            self->pre_roll_left = seconds > 0.0
                ? (uint64_t)(seconds * self->sample_rate + 0.5) : 0;
        }
        settling_block = 1;
    }

    for (i = 0; i < n_samples; i++) {
        if (self->state == 0) {
            self->run[i] = 0.0f;
            self->seek[i] = CV_HIGH;
            if (self->stem_run != NULL) {
                self->stem_run[i] = 0.0f;
            }
            if (self->stem_seek != NULL) {
                self->stem_seek[i] = CV_HIGH;
            }
        } else if (settling_block) {
            self->run[i] = 0.0f;
            self->seek[i] = CV_HIGH;
            if (self->stem_run != NULL) {
                self->stem_run[i] = 0.0f;
            }
            if (self->stem_seek != NULL) {
                self->stem_seek[i] = 0.0f;
            }
        } else if (self->pre_roll_left > 0) {
            /* Click starts at once; hold the stems off and at 0% while it
             * plays the lead-in. */
            self->run[i] = run_level;
            self->seek[i] = seek_level;
            if (self->stem_run != NULL) {
                self->stem_run[i] = 0.0f;
            }
            if (self->stem_seek != NULL) {
                self->stem_seek[i] = 0.0f;
            }
            self->pre_roll_left--;
        } else {
            /* Release the stems together: Seek 100% with Loop Mode on wraps to
             * Loop Start, and Enabled rises in the same sample. */
            self->run[i] = run_level;
            self->seek[i] = seek_level;
            if (self->stem_run != NULL) {
                self->stem_run[i] = CV_HIGH;
            }
            if (self->stem_seek != NULL) {
                self->stem_seek[i] = CV_HIGH;
            }
        }
        for (g = 0; g < GATE_COUNT; g++) {
            if (self->gate_left[g] > 0) {
                self->gate_value[g] += self->gate_step[g];
                self->gate_left[g]--;
                if (self->gate_left[g] == 0) {
                    self->gate_value[g] = self->gate_target[g];
                }
            }
            self->gate[g][i] = self->gate_value[g];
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
    free(instance);
}

static const void *
extension_data(const char *uri)
{
    (void)uri;
    return NULL;
}

static const LV2_Descriptor descriptor = {
    STEM_CYCLER_URI,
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
