# P4 Final Project

This repository is the project root. Project components live in subdirectories.

## Components

- `cubic/`: Linux TCP CUBIC baseline and the P4 forwarding/control-plane starter snapshot.

The initial P4 source snapshot was copied from the existing `p4-coding-template` working tree. Its original Git repository and files were left untouched; generated binaries and logs were not copied.

## Network note

The port terminals currently expose `192.168.104.x` addresses. Treat these as terminal/container addresses until packet captures and P4 port counters prove that test traffic traverses the allocated switch ports.
