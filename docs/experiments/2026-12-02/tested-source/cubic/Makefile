.PHONY: switch switch-p4 switch-ctrl ctrl-test clean


switch: switch-p4 ctrl-test

switch-p4: switch/simple_forward.p4 switch/header.p4 switch/parser.p4 config.h
	$(SDE_INSTALL)/bin/p4_build.sh $<


ctrl-test: ctrl/test.c
	gcc -I$$SDE_INSTALL/include -g -O2 -std=gnu11  -L/usr/local/lib -L$$SDE_INSTALL/lib \
		$< $(SDE_INSTALL)/lib/libboost_system.so.1.67.0 -o contrl_test \
		-ldriver  -lbfutils  -lm -lpthread  -lboost_system\
		-Wl,-rpath=/root/bf-sde-9.13.0/install/lib

clean:
	-rm -f contrl bf_drivers.log* zlog-cfg-cur

# .DEFAULT_GOAL :=
