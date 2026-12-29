@echo off
cpp -P -traditional -D__EMU__ -DFINALSYS -I. -Ih -x c++ dsp3.batt > dsp3_run.bat
call dsp3_run.bat
