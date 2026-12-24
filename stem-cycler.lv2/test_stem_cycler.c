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

extern const LV2_Descriptor *lv2_descriptor(uint32_t index);

typedef struct {
    const LV2_Descriptor *desc;
    LV2_Handle handle;
    float next_value;
    float tag_value;
    float run[BLOCK];
    float seek[BLOCK];
    float gate_bass[BLOCK];
    float gate_drums[BLOCK];
    float gate_vocals[BLOCK];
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
    rig->desc->connect_port(rig->handle, 0, &rig->next_value);
    rig->desc->connect_port(rig->handle, 1, &rig->tag_value);
    rig->desc->connect_port(rig->handle, 2, rig->run);
    rig->desc->connect_port(rig->handle, 3, rig->seek);
    rig->desc->connect_port(rig->handle, 4, rig->gate_bass);
    rig->desc->connect_port(rig->handle, 5, rig->gate_drums);
    rig->desc->connect_port(rig->handle, 6, rig->gate_vocals);
    rig->desc->activate(rig->handle);
    return 1;
}

static void
rig_run(Rig *rig, uint32_t n_samples)
{
    rig->desc->run(rig->handle, n_samples);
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
check_state(const Rig *rig, uint32_t index, int bits, const char *what)
{
    check_run_seek(rig, index, bits, what);
    check_gates(rig, index, bits, what);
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
    check_state(&rig, BLOCK - 1, 0, "initial 000 steady");

    for (step = 0; step < 8; step++) {
        int bits = expected_bits[step];
        const char *name = names[step];

        rig.next_value = 1.0f;
        rig_run(&rig, BLOCK);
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
    check_run_seek(&rig, 0, 7, "edge after 000 continues to 111");
    check_state(&rig, BLOCK - 1, 7, "edge after 000 continues to 111 steady");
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

int
main(void)
{
    test_cycle_order();
    test_neutral_and_edges();
    test_tag_reset();
    test_cv_levels_and_ramp();

    printf("test_stem_cycler: %d checks, %d failures\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
