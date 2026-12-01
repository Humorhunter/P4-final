.PHONY: switch-p4 ctrl-test clean

SDE_INSTALL ?= /root/bf-sde-9.13.0/install

switch-p4: switch/hpcc_int.p4 switch/header.p4 switch/parser.p4 config.h
	$(SDE_INSTALL)/bin/p4_build.sh $<

ctrl-test: ctrl/test.c ctrl/headers.h ctrl/switch_config.h config.h
	gcc -I$(SDE_INSTALL)/include -g -O2 -std=gnu11 -L/usr/local/lib -L$(SDE_INSTALL)/lib \
		ctrl/test.c $(SDE_INSTALL)/lib/libboost_system.so.1.67.0 -o hpcc_ctrl \
		-ldriver -lbfutils -lm -lpthread -lboost_system \
		-Wl,-rpath=$(SDE_INSTALL)/lib

clean:
	rm -f hpcc_ctrl bf_drivers.log* zlog-cfg-cur
