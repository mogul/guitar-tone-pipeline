SHELL := /bin/sh
CC ?= cc
PYTHON ?= python3
AARCH64_CC ?= aarch64-linux-gnu-gcc
CFLAGS ?= -O2 -std=c99 -Wall -Wextra -Werror
BUILD ?= build
BUNDLE := stem-announcer.lv2
BUNDLE_DIR := $(BUILD)/$(BUNDLE)
ARCHIVE := $(BUILD)/$(BUNDLE).tar.gz

.PHONY: all test check-bundle aarch64 bundle clean

all: test

$(BUILD):
	mkdir -p $(BUILD)

test: $(BUILD)/test_stem_announcer
	./$(BUILD)/test_stem_announcer

$(BUILD)/test_stem_announcer: stem-announcer.c test_stem_announcer.c | $(BUILD)
	$(CC) $(CFLAGS) -I. stem-announcer.c test_stem_announcer.c -lm -o $@

check-bundle:
	$(PYTHON) check_bundle.py .
	if [ -d "$(BUNDLE_DIR)" ]; then $(PYTHON) check_bundle.py "$(BUNDLE_DIR)"; fi

aarch64: | $(BUILD)
	mkdir -p $(BUNDLE_DIR)
	rm -rf $(BUNDLE_DIR)/clips
	$(AARCH64_CC) $(CFLAGS) -fPIC -shared -Wl,--no-undefined stem-announcer.c -o $(BUNDLE_DIR)/stem-announcer.so
	cp stem-announcer.ttl manifest.ttl $(BUNDLE_DIR)/
	cp -R clips $(BUNDLE_DIR)/
	tar -C $(BUILD) -czf $(ARCHIVE) $(BUNDLE)

bundle: aarch64 check-bundle

clean:
	rm -rf $(BUILD)
