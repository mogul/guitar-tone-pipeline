/*
 * Host test for the Stem Cycler LV2 plugin. It links the plugin C source
 * directly and drives the LV2 descriptor entry points the way a host does,
 * reading the CV output buffers sample by sample.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "lv2/lv2plug.in/ns/lv2core/lv2.h"

#define RATE 48000.0
#define BLOCK 1024
#define TOL 1e-4f
#define FLIP_NEUTRAL 0.5f

extern const LV2_Descriptor *lv2_descriptor(uint32_t index);

typedef struct {
    const LV2_Descriptor *desc;
    LV2_Handle handle;
    float next_value;
    float tag_value;
    float flip_bass;
    float flip_drums;
    float flip_vocals;
    float pre_roll;
    float snapshot;
    float click_loop;
    float state;
    int reset_triggers;
    float run[BLOCK];
    float seek[BLOCK];
    float gate_bass[BLOCK];
    float gate_drums[BLOCK];
    float gate_vocals[BLOCK];
    float stem_run[BLOCK];
    float stem_seek[BLOCK];
    float click_loop_cv[BLOCK];
} Rig;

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

static void
check_near(float actual, float expected, const char *what)
{
    checks++;
    if (fabsf(actual - expected) > TOL) {
        failures++;
        printf("FAIL: %s (got %.6f, expected %.6f)\n", what, actual, expected);
    }
}

static int
rig_init(Rig *rig, double rate)
{
    memset(rig, 0, sizeof(*rig));
    rig->desc = lv2_descriptor(0);
    check_true(rig->desc != NULL, "descriptor 0 exists");
    check_true(lv2_descriptor(1) == NULL, "descriptor 1 is NULL");
    if (rig->desc == NULL) {
        return 0;
    }
    check_true(strcmp(rig->desc->URI, "urn:mogul:stem-cycler") == 0,
               "plugin URI is urn:mogul:stem-cycler");
    rig->handle = rig->desc->instantiate(rig->desc, rate, ".", NULL);
    check_true(rig->handle != NULL, "plugin instantiate returns a handle");
    if (rig->handle == NULL) {
        return 0;
    }
    rig->next_value = 0.5f;
    rig->tag_value = 0.0f;
    rig->flip_bass = FLIP_NEUTRAL;
    rig->flip_drums = FLIP_NEUTRAL;
    rig->flip_vocals = FLIP_NEUTRAL;
    rig->pre_roll = 0.0f;
    rig->snapshot = 0.0f;
    rig->click_loop = 0.0f;
    rig->reset_triggers = 1;
    rig->desc->connect_port(rig->handle, 0, &rig->next_value);
    rig->desc->connect_port(rig->handle, 1, &rig->tag_value);
    rig->desc->connect_port(rig->handle, 2, rig->run);
    rig->desc->connect_port(rig->handle, 3, rig->seek);
    rig->desc->connect_port(rig->handle, 4, rig->gate_bass);
    rig->desc->connect_port(rig->handle, 5, rig->gate_drums);
    rig->desc->connect_port(rig->handle, 6, rig->gate_vocals);
    rig->desc->connect_port(rig->handle, 7, &rig->flip_bass);
    rig->desc->connect_port(rig->handle, 8, &rig->flip_drums);
    rig->desc->connect_port(rig->handle, 9, &rig->flip_vocals);
    rig->desc->connect_port(rig->handle, 10, &rig->state);
    rig->desc->connect_port(rig->handle, 11, &rig->pre_roll);
    rig->desc->connect_port(rig->handle, 12, rig->stem_run);
    rig->desc->connect_port(rig->handle, 13, rig->stem_seek);
    rig->desc->connect_port(rig->handle, 14, &rig->snapshot);
    rig->desc->connect_port(rig->handle, 15, &rig->click_loop);
    rig->desc->connect_port(rig->handle, 16, rig->click_loop_cv);
    rig->desc->activate(rig->handle);
    return 1;
}

static void
rig_run(Rig *rig, uint32_t n_samples)
{
    rig->desc->run(rig->handle, n_samples);
    /* mod-host resets a pprops:trigger port to its 0.5 default after each
     * processed block. */
    if (rig->reset_triggers) {
        if (rig->flip_bass != FLIP_NEUTRAL) {
            rig->flip_bass = FLIP_NEUTRAL;
        }
        if (rig->flip_drums != FLIP_NEUTRAL) {
            rig->flip_drums = FLIP_NEUTRAL;
        }
        if (rig->flip_vocals != FLIP_NEUTRAL) {
            rig->flip_vocals = FLIP_NEUTRAL;
        }
    }
}

static void
rig_free(Rig *rig)
{
    if (rig->handle != NULL && rig->desc != NULL) {
        rig->desc->deactivate(rig->handle);
        rig->desc->cleanup(rig->handle);
    }
}

static void
check_run_seek(const Rig *rig, uint32_t index, int bits, const char *what)
{
    char message[160];

    snprintf(message, sizeof(message), "%s run", what);
    check_near(rig->run[index], bits == 0 ? 0.0f : 10.0f, message);
    snprintf(message, sizeof(message), "%s seek", what);
    check_near(rig->seek[index], bits == 0 ? 10.0f : 0.0f, message);
}

static void
check_gates(const Rig *rig, uint32_t index, int bits, const char *what)
{
    char message[160];

    /* State 000 holds all gates at 10 V while the players are parked. */
    snprintf(message, sizeof(message), "%s gate_bass", what);
    check_near(rig->gate_bass[index], (bits == 0 || (bits & 4)) ? 10.0f : 0.0f, message);
    snprintf(message, sizeof(message), "%s gate_drums", what);
    check_near(rig->gate_drums[index], (bits == 0 || (bits & 2)) ? 10.0f : 0.0f, message);
    snprintf(message, sizeof(message), "%s gate_vocals", what);
    check_near(rig->gate_vocals[index], (bits == 0 || (bits & 1)) ? 10.0f : 0.0f, message);
}

static void
check_stems(const Rig *rig, uint32_t index, int bits, const char *what)
{
    char message[160];

    snprintf(message, sizeof(message), "%s stem_run", what);
    check_near(rig->stem_run[index], bits == 0 ? 0.0f : 10.0f, message);
    snprintf(message, sizeof(message), "%s stem_seek", what);
    check_near(rig->stem_seek[index], 10.0f, message);
}

static void
check_state(const Rig *rig, uint32_t index, int bits, const char *what)
{
    check_run_seek(rig, index, bits, what);
    check_stems(rig, index, bits, what);
    check_gates(rig, index, bits, what);
}

static void
check_state_index(const Rig *rig, int state, const char *what)
{
    char message[160];

    snprintf(message, sizeof(message), "%s state output", what);
    check_near(rig->state, (float)state, message);
}

static void
set_flip(Rig *rig, int stem, float value)
{
    if (stem == 0) {
        rig->flip_bass = value;
    } else if (stem == 1) {
        rig->flip_drums = value;
    } else {
        rig->flip_vocals = value;
    }
}

/* One trigger pulse as mod-host delivers it: the level is seen for one block
 * and the host returns the port to its 0.5 default for the next block. */
static void
flip_level(Rig *rig, int stem, float level)
{
    set_flip(rig, stem, level);
    rig_run(rig, BLOCK);
    rig_run(rig, BLOCK);
}

static void
flip_high(Rig *rig, int stem)
{
    flip_level(rig, stem, 1.0f);
}

static void
flip_low(Rig *rig, int stem)
{
    flip_level(rig, stem, 0.0f);
}

static void
edge_and_settle(Rig *rig, float level)
{
    rig->next_value = level;
    rig_run(rig, BLOCK);
    rig->next_value = 0.5f;
    rig_run(rig, BLOCK);
}

static void
test_cycle_order(void)
{
    Rig rig;
    int expected_bits[8] = { 7, 6, 5, 4, 3, 2, 1, 0 };
    const char *names[8] = { "111", "110", "101", "100", "011", "010", "001", "000" };
    int step;

    if (!rig_init(&rig, RATE)) {
        return;
    }

    printf("cycle-order: default neutral state\n");
    rig_run(&rig, BLOCK);
    check_state(&rig, 0, 0, "initial 000");
    check_state_index(&rig, 0, "initial 000");
    check_state(&rig, BLOCK - 1, 0, "initial 000 steady");

    for (step = 0; step < 8; step++) {
        int bits = expected_bits[step];
        const char *name = names[step];
        int expected_state = (step + 1) % 8;

        rig.next_value = 1.0f;
        rig_run(&rig, BLOCK);
        check_state_index(&rig, expected_state, "edge state readback");
        check_run_seek(&rig, 0, bits, "edge first sample");
        if (bits == 0) {
            check_gates(&rig, 0, 0, "state 000 gate reset at first sample");
        }
        printf("cycle-order: edge %d -> %s first run=%.3f seek=%.3f bass=%.3f drums=%.3f vocals=%.3f\n",
               step + 1, name, rig.run[0], rig.seek[0], rig.gate_bass[0],
               rig.gate_drums[0], rig.gate_vocals[0]);

        rig.next_value = 0.5f;
        rig_run(&rig, BLOCK);
        check_run_seek(&rig, BLOCK - 1, bits, "steady run and seek");
        check_gates(&rig, BLOCK - 1, bits, "steady gates");
        printf("cycle-order: steady %s run=%.1f seek=%.1f gate_bass=%.1f gate_drums=%.1f gate_vocals=%.1f\n",
               name, rig.run[BLOCK - 1], rig.seek[BLOCK - 1],
               rig.gate_bass[BLOCK - 1], rig.gate_drums[BLOCK - 1],
               rig.gate_vocals[BLOCK - 1]);
    }

    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 1, "edge after 000 state readback");
    check_run_seek(&rig, 0, 7, "edge after 000 continues to 111");
    check_state(&rig, BLOCK - 1, 7, "edge after 000 continues to 111 steady");
    rig_free(&rig);
}

static void
test_flip_mixes_and_state(void)
{
    Rig rig;

    if (!rig_init(&rig, RATE)) {
        return;
    }

    printf("flips: high and low pulses each toggle, reaching all eight mixes\n");
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "initial 000");

    /* The LCD Parameters menu commits On (1.0) and Off (0.0); both toggle. */
    flip_low(&rig, 0);
    check_state(&rig, BLOCK - 1, 4, "flip_bass off pulse 000 -> 100");
    check_state_index(&rig, 4, "flip_bass off pulse state readback");
    flip_high(&rig, 0);
    check_state(&rig, BLOCK - 1, 0, "flip_bass on pulse 100 -> 000");
    check_state_index(&rig, 0, "flip_bass on pulse state readback");
    flip_low(&rig, 0);
    check_state(&rig, BLOCK - 1, 4, "flip_bass second off pulse 000 -> 100");
    flip_low(&rig, 0);
    check_state(&rig, BLOCK - 1, 0, "flip_bass repeated off pulse 100 -> 000");
    flip_high(&rig, 0);
    check_state(&rig, BLOCK - 1, 4, "flip_bass on pulse 000 -> 100");
    flip_high(&rig, 0);
    check_state(&rig, BLOCK - 1, 0, "flip_bass repeated on pulse 100 -> 000");

    printf("flips: neutral 0.5 holds the mix, ramp starts on the toggle block\n");
    set_flip(&rig, 0, 1.0f);
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 4, "flip_bass from 000 reads 4");
    check_near(rig.gate_drums[0], 10.0f - 10.0f / 720.0f,
               "flip_bass 000 to 100 starts drums gate ramp at 48 kHz");
    check_near(rig.gate_bass[0], 10.0f, "flip_bass 000 to 100 keeps bass gate at 10 V");
    rig_run(&rig, BLOCK);
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 4, "neutral blocks keep 100");
    check_state_index(&rig, 4, "neutral blocks keep state 4");

    flip_high(&rig, 1);
    check_state(&rig, BLOCK - 1, 6, "flip_drums 100 -> 110");
    check_state_index(&rig, 2, "flip_drums 110 state readback");

    flip_low(&rig, 1);
    check_state(&rig, BLOCK - 1, 4, "flip_drums off pulse 110 -> 100");
    check_state_index(&rig, 4, "flip_drums back 100 state readback");

    flip_high(&rig, 2);
    check_state(&rig, BLOCK - 1, 5, "flip_vocals 100 -> 101");
    check_state_index(&rig, 3, "flip_vocals 101 state readback");

    flip_low(&rig, 1);
    check_state(&rig, BLOCK - 1, 7, "flip_drums 101 -> 111");
    check_state_index(&rig, 1, "flip_drums 111 state readback");

    flip_high(&rig, 0);
    check_state(&rig, BLOCK - 1, 3, "flip_bass 111 -> 011");
    check_state_index(&rig, 5, "flip_bass 011 state readback");

    flip_low(&rig, 2);
    check_state(&rig, BLOCK - 1, 2, "flip_vocals 011 -> 010");
    check_state_index(&rig, 6, "flip_vocals 010 state readback");

    flip_high(&rig, 1);
    check_state_index(&rig, 0, "flip_drums 010 -> 000 state readback");
    check_state(&rig, 0, 0, "flip_drums 010 -> 000 parks gates at first sample");
    check_state(&rig, BLOCK - 1, 0, "flip_drums reaches 000");

    flip_low(&rig, 2);
    check_state(&rig, BLOCK - 1, 1, "flip_vocals 000 -> 001");
    check_state_index(&rig, 7, "flip_vocals 001 state readback");

    flip_high(&rig, 0);
    check_state(&rig, BLOCK - 1, 5, "flip_bass 001 -> 101");
    check_state_index(&rig, 3, "flip_bass 101 state readback");

    flip_low(&rig, 1);
    check_state(&rig, BLOCK - 1, 7, "flip_drums 101 -> 111 (101 + flip_drums = 111)");
    check_state_index(&rig, 1, "flip_drums 111 state readback");

    printf("flips: a held high at a host without trigger reset does not repeat\n");
    if (!rig_init(&rig, RATE)) {
        return;
    }
    rig.reset_triggers = 0;
    rig.flip_bass = 1.0f;
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 4, "held flip first block reads 4");
    check_state(&rig, BLOCK - 1, 4, "held flip first block reaches 100");
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 4, "held flip second block stays 4");
    check_state(&rig, BLOCK - 1, 4, "held flip second block stays 100");
    rig.flip_bass = 0.0f;
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "falling to low toggles once to 000");
    check_state(&rig, 0, 0, "falling to low to 000 parks at first sample");
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "held low stays 000");
    rig.flip_bass = FLIP_NEUTRAL;
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "neutral after low stays 000");
    rig.flip_bass = 1.0f;
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 4, "second rising edge toggles to 100");
    check_run_seek(&rig, 0, 4, "second rising edge to 100 switches run and seek at first sample");
    check_state(&rig, BLOCK - 1, 4, "second rising edge to 100 ramps gates over 15 ms");
    rig_free(&rig);
}

static void
test_flip_tag_precedence(void)
{
    Rig rig;

    if (!rig_init(&rig, RATE)) {
        return;
    }

    flip_high(&rig, 0);
    flip_high(&rig, 2);
    check_state_index(&rig, 3, "setup reaches 101");

    printf("flips: tag change ignores same-block high and low flips\n");
    rig.tag_value = 9.0f;
    set_flip(&rig, 0, 1.0f);
    set_flip(&rig, 1, 1.0f);
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "tag reset with high flips reads 0");
    check_state(&rig, BLOCK - 1, 0, "tag reset ignores same-block high flips");

    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "neutral after tag reset stays 0");

    rig.tag_value = 10.0f;
    set_flip(&rig, 2, 0.0f);
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "tag reset with a low flip reads 0");
    check_state(&rig, BLOCK - 1, 0, "tag reset ignores same-block low flip");

    flip_high(&rig, 1);
    check_state_index(&rig, 6, "flip after tag reset reaches 010");
    check_state(&rig, BLOCK - 1, 2, "flip after tag reset maps 010 gates");

    printf("flips: tag change resets a playing state reached by flips\n");
    flip_low(&rig, 1);
    check_state_index(&rig, 0, "flip_drums returns 010 to 000");
    flip_high(&rig, 2);
    check_state_index(&rig, 7, "setup reaches 001");
    rig.tag_value = 11.0f;
    set_flip(&rig, 2, 1.0f);
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "tag reset from 001 reads 0");
    check_state(&rig, 0, 0, "tag reset from 001 parks at first sample");
    check_state(&rig, BLOCK - 1, 0, "tag reset from 001 stays 000");
    rig_run(&rig, BLOCK);
    check_state_index(&rig, 0, "neutral after tag reset stays 0");
    rig_free(&rig);
}

static void
test_neutral_and_edges(void)
{
    Rig rig;
    static const float neutral_values[3] = { 0.26f, 0.5f, 0.74f };
    int i;

    if (!rig_init(&rig, RATE)) {
        return;
    }

    printf("neutral-edge: middle values stay 000\n");
    for (i = 0; i < 3; i++) {
        rig.next_value = neutral_values[i];
        rig_run(&rig, BLOCK);
        check_state(&rig, BLOCK - 1, 0, "neutral value leaves state 000");
    }

    rig.next_value = 0.25f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 7, "0.25 is low and advances to 111");
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);

    rig.next_value = 0.75f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 6, "0.75 is high and advances to 110");
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);

    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 5, "high edge advances to 101");
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 5, "held high does not advance again");
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 5, "neutral leaves 101");
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 4, "high after neutral advances to 100");
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);

    rig.next_value = 0.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 3, "low edge advances to 011");
    rig.next_value = 0.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 3, "held low does not advance again");
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 3, "neutral leaves 011");
    rig.next_value = 0.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 2, "low after neutral advances to 010");

    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 1, "high directly after low advances to 001");
    rig.next_value = 0.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 0, "low directly after high advances to 000");
    check_gates(&rig, 0, 0, "state 000 gate reset at first sample");
    rig_free(&rig);

    if (rig_init(&rig, RATE)) {
        rig.next_value = 0.0f;
        rig_run(&rig, BLOCK);
        check_state(&rig, BLOCK - 1, 7, "initial low edge advances once from 000 to 111");
        rig.next_value = 0.0f;
        rig_run(&rig, BLOCK);
        check_state(&rig, BLOCK - 1, 7, "initial held low does not advance again");
        rig_free(&rig);
    }
}

static void
test_tag_reset(void)
{
    Rig rig;

    if (!rig_init(&rig, RATE)) {
        return;
    }

    edge_and_settle(&rig, 1.0f);
    edge_and_settle(&rig, 1.0f);
    edge_and_settle(&rig, 1.0f);
    check_state(&rig, BLOCK - 1, 5, "setup reaches 101");

    rig.tag_value = 0.0f;
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 5, "unchanged tag keeps 101");

    printf("tag-reset: tag 0 -> 5 from 101\n");
    rig.tag_value = 5.0f;
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);
    check_state(&rig, 0, 0, "tag reset first sample is 000");
    check_state(&rig, BLOCK - 1, 0, "tag reset stays 000");

    edge_and_settle(&rig, 1.0f);
    check_state(&rig, BLOCK - 1, 7, "next edge after tag reset advances to 111");
    edge_and_settle(&rig, 1.0f);
    check_state(&rig, BLOCK - 1, 6, "next edge advances to 110");

    printf("tag-reset: tag 5 -> 6 with a next high edge in the same block\n");
    rig.tag_value = 6.0f;
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, 0, 0, "same-block tag reset and ignored edge first sample is 000");
    check_state(&rig, BLOCK - 1, 0, "same-block tag reset and ignored edge stays 000");

    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 0, "held high after ignored edge does not advance");

    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 0, "neutral clears the ignored edge");
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 7, "new high after neutral advances to 111");
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);

    rig.next_value = 1.0f;
    rig_run(&rig, 100);
    check_true(rig.gate_vocals[0] > 0.0f && rig.gate_vocals[0] < 10.0f,
               "setup enters 110 with vocals ramping");
    printf("tag-reset: tag 6 -> 7 in the middle of a vocals ramp\n");
    rig.next_value = 0.5f;
    rig.tag_value = 7.0f;
    rig_run(&rig, 1);
    check_state(&rig, 0, 0, "mid-ramp tag reset snaps state 000 at first sample");

    rig_free(&rig);
}

static void
test_cv_levels_and_ramp(void)
{
    Rig rig;
    Rig rig44;
    Rig rig_block;
    int i;
    int zero_index;
    float first_step;

    if (!rig_init(&rig, RATE)) {
        return;
    }

    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 0, "initial 000 levels");

    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_run_seek(&rig, 0, 7, "000 to 111 run and seek change at first sample");
    check_gates(&rig, 0, 7, "000 to 111 gates stay at 10 V");
    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);

    printf("gate-levels: 111 to 110 vocals ramp over 15 ms at 48 kHz\n");
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_run_seek(&rig, 0, 6, "111 to 110 run and seek change at first sample");
    check_near(rig.gate_bass[0], 10.0f, "111 to 110 bass first sample");
    check_near(rig.gate_drums[0], 10.0f, "111 to 110 drums first sample");

    first_step = 10.0f - 10.0f / 720.0f;
    check_near(rig.gate_vocals[0], first_step, "vocals ramp first sample at 48 kHz");
    check_true(rig.gate_vocals[0] > 9.9f && rig.gate_vocals[0] < 10.0f,
               "vocals ramp does not jump at first sample");
    for (i = 1; i <= 719; i++) {
        check_true(rig.gate_vocals[i] <= rig.gate_vocals[i - 1] + 1e-5f,
                   "vocals ramp is monotonic");
    }
    check_true(rig.gate_vocals[718] > 0.0f && rig.gate_vocals[718] < 0.02f,
               "vocals ramp is almost at 0 V one sample before 720");
    check_near(rig.gate_vocals[719], 0.0f, "vocals ramp reaches 0 V at sample 720");
    for (i = 720; i < BLOCK; i++) {
        check_near(rig.gate_vocals[i], 0.0f, "vocals holds 0 V after the ramp");
    }
    printf("gate-levels: ramp samples vocals[0]=%.6f vocals[718]=%.6f vocals[719]=%.6f\n",
           rig.gate_vocals[0], rig.gate_vocals[718], rig.gate_vocals[719]);

    rig.next_value = 0.5f;
    rig_run(&rig, BLOCK);

    edge_and_settle(&rig, 1.0f);
    check_state(&rig, BLOCK - 1, 5, "steady 101 gates");
    edge_and_settle(&rig, 1.0f);
    check_state(&rig, BLOCK - 1, 4, "steady 100 gates");
    edge_and_settle(&rig, 1.0f);
    check_state(&rig, BLOCK - 1, 3, "steady 011 gates");
    edge_and_settle(&rig, 1.0f);
    check_state(&rig, BLOCK - 1, 2, "steady 010 gates");
    edge_and_settle(&rig, 1.0f);
    check_state(&rig, BLOCK - 1, 1, "steady 001 gates");

    printf("gate-levels: 001 to 000 resets gates at first sample\n");
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, 0, 0, "001 to 000 run, seek and gates at first sample");
    check_state(&rig, BLOCK - 1, 0, "001 to 000 steady");
    rig_free(&rig);

    if (!rig_init(&rig44, 44100.0)) {
        return;
    }
    rig44.next_value = 1.0f;
    rig_run(&rig44, BLOCK);
    rig44.next_value = 0.5f;
    rig_run(&rig44, BLOCK);
    rig44.next_value = 1.0f;
    rig_run(&rig44, BLOCK);
    zero_index = -1;
    for (i = 0; i < BLOCK; i++) {
        if (rig44.gate_vocals[i] == 0.0f) {
            zero_index = i;
            break;
        }
    }
    check_true(zero_index == 661, "44100 Hz ramp takes 662 samples for 15 ms");
    printf("gate-levels: 44100 Hz vocals first zero at sample %d (662 samples)\n",
           zero_index);
    rig_free(&rig44);

    if (!rig_init(&rig_block, RATE)) {
        return;
    }
    rig_block.next_value = 1.0f;
    rig_run(&rig_block, 256);
    rig_block.next_value = 0.5f;
    rig_run(&rig_block, 256);
    rig_block.next_value = 1.0f;
    rig_run(&rig_block, 256);
    check_near(rig_block.gate_vocals[0], 10.0f - 10.0f / 720.0f,
               "first 256-sample block first sample");
    rig_block.next_value = 0.5f;
    rig_run(&rig_block, 256);
    check_near(rig_block.gate_vocals[0], 10.0f - 257.0f * 10.0f / 720.0f,
               "second 256-sample block first sample");
    rig_run(&rig_block, 256);
    check_near(rig_block.gate_vocals[0], 10.0f - 513.0f * 10.0f / 720.0f,
               "third 256-sample block first sample");
    rig_run(&rig_block, 256);
    check_near(rig_block.gate_vocals[0], 0.0f,
               "fourth 256-sample block first sample");
    printf("gate-levels: 256-sample block first samples vocals[0]=%.6f, %.6f, %.6f, %.6f\n",
           10.0f - 10.0f / 720.0f, 10.0f - 257.0f * 10.0f / 720.0f,
           10.0f - 513.0f * 10.0f / 720.0f, 0.0f);
    rig_free(&rig_block);
}


static void
test_pre_roll(void)
{
    Rig rig;
    long offset;
    long released_at = -1;
    int b;
    uint32_t i;
    int stem_run_zero_to_high_bad = 0;
    int stem_seek_bad = 0;
    int click_bad = 0;

    if (!rig_init(&rig, RATE)) {
        return;
    }

    printf("pre-roll: click starts at once and stems release after pre_roll seconds\n");
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 0, "pre-roll setup parked");
    rig.pre_roll = 2.0f;
    rig.next_value = 1.0f;
    for (b = 0; b < 96; b++) {
        rig_run(&rig, BLOCK);
        if (b == 0) {
            rig.next_value = 0.5f;
        }
        offset = (long)b * BLOCK;
        for (i = 0; i < BLOCK; i++) {
            if (rig.run[i] != 10.0f || rig.seek[i] != 0.0f) {
                click_bad = 1;
            }
            if (rig.stem_run[i] != 0.0f) {
                if (released_at < 0) {
                    released_at = offset + (long)i;
                }
                if (rig.stem_run[i] != 10.0f) {
                    stem_run_zero_to_high_bad = 1;
                }
                if (rig.stem_seek[i] != 10.0f) {
                    stem_seek_bad = 1;
                }
            } else {
                if (released_at >= 0) {
                    stem_run_zero_to_high_bad = 1;
                }
                if (rig.stem_seek[i] != 0.0f) {
                    stem_seek_bad = 1;
                }
            }
        }
    }
    check_true(!click_bad, "pre-roll click run is 10 V and click seek 0 V from first sample");
    check_true(released_at == 96000, "pre-roll 2.0 s at 48 kHz releases stems at sample 96000");
    check_true(!stem_run_zero_to_high_bad, "stem run stays low then rises once and stays high");
    check_true(!stem_seek_bad, "stem seek stays 0 V until release then 10 V");
    check_state(&rig, BLOCK - 1, 7, "pre-roll released 111 stays playing");
    check_state_index(&rig, 1, "pre-roll released state is 111");
    printf("pre-roll: released at sample %ld\n", released_at);

    printf("pre-roll: a mix change among playing states does not retrigger the lead-in\n");
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    rig.next_value = 0.5f;
    check_run_seek(&rig, 0, 6, "mix change 111 to 110 keeps click running at first sample");
    check_stems(&rig, 0, 6, "mix change 111 to 110 keeps stems running at first sample");
    rig_run(&rig, BLOCK);
    check_state(&rig, BLOCK - 1, 6, "mix change 111 to 110 reaches steady gates");

    printf("pre-roll: tag reset cancels a lead-in and the next start runs the full lead-in\n");
    rig.pre_roll = 1.0f;
    rig.tag_value = 43.0f;
    rig_run(&rig, BLOCK);
    check_state(&rig, 0, 0, "tag reset cancels pre-roll at first sample");
    check_state(&rig, BLOCK - 1, 0, "tag reset parks");
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    rig.next_value = 0.5f;
    check_near(rig.stem_run[0], 0.0f, "new pre-roll starts with stems low");
    check_near(rig.stem_seek[0], 0.0f, "new pre-roll starts with stem seek 0 V");
    check_near(rig.stem_run[BLOCK - 1], 0.0f, "new pre-roll still low in first block");
    rig.tag_value = 44.0f;
    rig_run(&rig, BLOCK);
    check_near(rig.stem_run[0], 0.0f, "mid pre-roll tag reset parks stems low");
    check_near(rig.stem_seek[0], 10.0f, "mid pre-roll tag reset returns stem seek to 10 V");

    printf("pre-roll: a flip from parked starts the lead-in too\n");
    rig.pre_roll = 0.5f;
    set_flip(&rig, 0, 1.0f);
    rig_run(&rig, BLOCK);
    set_flip(&rig, 0, FLIP_NEUTRAL);
    check_near(rig.stem_run[0], 0.0f, "flip from parked holds stems low during pre-roll");
    check_near(rig.stem_seek[0], 0.0f, "flip from parked holds stem seek 0 V during pre-roll");
    {
        long release = -1;
        int bad = 0;
        for (b = 0; b < 24; b++) {
            rig_run(&rig, BLOCK);
            offset = (long)(b + 1) * BLOCK;
            for (i = 0; i < BLOCK; i++) {
                if (rig.stem_run[i] == 0.0f) {
                    if (release >= 0) {
                        bad = 1;
                    }
                } else {
                    if (release < 0) {
                        release = offset + (long)i;
                    }
                    if (rig.stem_run[i] != 10.0f || rig.stem_seek[i] != 10.0f) {
                        bad = 1;
                    }
                }
            }
        }
        check_true(!bad && release == 24000, "flip pre-roll releases at sample 24000");
    }
    rig_free(&rig);
}


static void
test_snapshot_retrigger(void)
{
    Rig rig;
    int b;
    uint32_t i;
    long offset = 0;
    long click_restart = -1;
    long stem_release = -1;
    int hold_ok = 1;
    int parked_ok = 1;

    if (!rig_init(&rig, RATE)) {
        return;
    }
    printf("snapshot: a snapshot change while playing keeps the mix and pre-rolls the new section\n");
    rig.pre_roll = 0.5f;
    rig_run(&rig, BLOCK);
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    rig.next_value = 0.5f;
    for (b = 0; b < 30; b++) {
        rig_run(&rig, BLOCK);
    }
    check_state(&rig, BLOCK - 1, 7, "before snapshot change playing 111");
    rig.snapshot = 7.0f;
    for (b = 0; b < 60; b++) {
        rig_run(&rig, BLOCK);
        for (i = 0; i < BLOCK; i++) {
            long pos = offset + (long)i;
            float run = rig.run[i];
            float seek = rig.seek[i];
            float stem_run = rig.stem_run[i];
            float stem_seek = rig.stem_seek[i];
            if (b == 0) {
                if (run != 0.0f || seek != 10.0f || stem_run != 0.0f || stem_seek != 0.0f) {
                    hold_ok = 0;
                }
                if (rig.gate_bass[i] != 10.0f || rig.gate_drums[i] != 10.0f ||
                    rig.gate_vocals[i] != 10.0f) {
                    hold_ok = 0;
                }
            }
            if (click_restart < 0 && run == 10.0f && seek == 0.0f) {
                click_restart = pos;
            }
            if (click_restart >= 0 && pos < click_restart + 24000) {
                if (run != 10.0f || seek != 0.0f || stem_run != 0.0f || stem_seek != 0.0f) {
                    hold_ok = 0;
                }
            }
            if (stem_release < 0 && stem_run == 10.0f && stem_seek == 10.0f) {
                stem_release = pos;
                if (pos != click_restart + 24000) {
                    hold_ok = 0;
                }
            }
        }
        offset += BLOCK;
    }
    check_true(hold_ok, "snapshot settle holds all off, then click restarts and stems release 0.5 s later");
    check_true(click_restart == 24 * BLOCK, "snapshot settle keeps the whole 0.5 s block then restarts click at block 24");
    check_true(stem_release == click_restart + 24000, "snapshot pre-roll releases stems 24000 samples after click restart");
    check_state(&rig, BLOCK - 1, 7, "after snapshot retrigger keeps 111");
    check_state_index(&rig, 1, "after snapshot retrigger state is 111");

    printf("snapshot: a snapshot change while parked stays parked\n");
    rig.tag_value = 43.0f;
    rig_run(&rig, BLOCK);
    rig.snapshot = 8.0f;
    rig_run(&rig, BLOCK);
    for (i = 0; i < BLOCK; i++) {
        if (rig.run[i] != 0.0f || rig.seek[i] != 10.0f ||
            rig.stem_run[i] != 0.0f || rig.stem_seek[i] != 10.0f ||
            rig.gate_bass[i] != 10.0f || rig.gate_drums[i] != 10.0f ||
            rig.gate_vocals[i] != 10.0f) {
            parked_ok = 0;
        }
    }
    check_true(parked_ok, "parked snapshot change leaves all four players parked");
    check_state_index(&rig, 0, "parked snapshot change stays 000");
    rig_free(&rig);
}


static void
test_click_loop_cv(void)
{
    Rig rig;
    uint32_t i;
    int ok = 1;

    printf("click loop: CV holds the snapshot loop percent scaled to 0-10 V\n");
    if (!rig_init(&rig, RATE)) {
        return;
    }
    rig.click_loop = 15.797130446f;
    rig_run(&rig, BLOCK);
    for (i = 0; i < BLOCK; i++) {
        if (fabsf(rig.click_loop_cv[i] - 1.5797130446f) > TOL) {
            ok = 0;
        }
    }
    check_true(ok, "click loop CV is loop percent times 0.1 V in state 000");
    rig.next_value = 1.0f;
    rig_run(&rig, BLOCK);
    rig.click_loop = 100.0f;
    rig_run(&rig, BLOCK);
    ok = 1;
    for (i = 0; i < BLOCK; i++) {
        if (fabsf(rig.click_loop_cv[i] - 10.0f) > TOL) {
            ok = 0;
        }
    }
    check_true(ok, "click loop CV reaches 10 V at 100 percent while playing");
    rig.click_loop = -5.0f;
    rig_run(&rig, BLOCK);
    check_near(rig.click_loop_cv[BLOCK - 1], 0.0f, "click loop CV clamps negative percent to 0 V");
    rig.click_loop = 150.0f;
    rig_run(&rig, BLOCK);
    check_near(rig.click_loop_cv[0], 10.0f, "click loop CV clamps over-range percent to 10 V");
    rig_free(&rig);
}

int
main(void)
{
    test_cycle_order();
    test_neutral_and_edges();
    test_tag_reset();
    test_cv_levels_and_ramp();
    test_flip_mixes_and_state();
    test_flip_tag_precedence();
    test_pre_roll();
    test_snapshot_retrigger();
    test_click_loop_cv();

    printf("test_stem_cycler: %d checks, %d failures\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
