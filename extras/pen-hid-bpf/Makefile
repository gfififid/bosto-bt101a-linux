# SPDX-License-Identifier: GPL-2.0-only
KERNEL_TREE ?= /usr/src/kernels/$(shell uname -r)
CLANG ?= clang
SANITIZERS ?=
BPF_INCLUDES ?= $(KERNEL_TREE)/tools/bpf/resolve_btfids/libbpf/include
TARGET := build/0010-Bosto__BT-101A.bpf.o

.PHONY: all test clean
all: $(TARGET)

$(TARGET): 0010-Bosto__BT-101A.bpf.c bosto_descriptor.h
	mkdir -p build
	$(CLANG) -target bpf -O2 -g -Wall -Werror -I$(KERNEL_TREE) -I$(BPF_INCLUDES) -c $< -o $@

build/test_descriptor: test_descriptor.c bosto_descriptor.h
	mkdir -p build
	$(CC) -std=c11 -O2 -Wall -Wextra -Werror $(SANITIZERS) $< -o $@

test: $(TARGET) build/test_descriptor
	./build/test_descriptor
	udev-hid-bpf inspect $(TARGET)
	python3 -m unittest -v test_install.py test_semantics.py

clean:
	rm -rf build
