#!/bin/sh
set -eu
cc -O2 -I"${LO_INCLUDE:-headers/kit/usr/include}" -c kit.c -o kit.o
rustc -O --edition 2021 -C strip=symbols -C link-arg=kit.o -l dl engine.rs -o server/dashboard/office-engine
