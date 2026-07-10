@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"

echo ========================================
echo v3_stage_c.1 感知预测模块一键运行
echo ========================================
echo 当前目录：%CD%
echo.

python run_full_prediction_module.py %*

set RUN_CODE=%ERRORLEVEL%
echo.
if not "%RUN_CODE%"=="0" (
    echo 运行失败，退出码：%RUN_CODE%
    echo 请查看上方中文错误提示；如需详细堆栈，可执行：
    echo python run_full_prediction_module.py --debug
    pause
    exit /b %RUN_CODE%
)

echo 运行完成。结果位于：
echo %CD%\示例与验证\总启动运行结果\最新时间戳子目录
pause
exit /b 0
