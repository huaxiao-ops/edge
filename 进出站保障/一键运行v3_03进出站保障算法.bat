@echo off
setlocal
cd /d "%~dp0"
echo Running v3_03 integrated bus priority algorithm in SUMO online table-loop mode...
python run_v3_03_integrated_algorithm.py --input-mode sumo_online_table_loop --max-steps 7200
echo.
echo Finished. Check the printed run_summary path above.
pause
