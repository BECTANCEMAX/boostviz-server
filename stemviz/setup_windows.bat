@echo off
REM Installation StemViz (Windows + GPU NVIDIA). Prerequis : Python 3.10-3.13, Node.js 18+, FFmpeg dans le PATH.
cd /d %~dp0
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
REM RTX 50xx (Blackwell) : PyTorch compile pour CUDA 12.8
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128 || goto :err
pip install -r requirements.txt || goto :err
cd remotion && call npm install && cd ..
python -c "import torch;print('CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"
echo.
echo Installation terminee. Depose une musique dans input\ puis lance generer.bat
goto :eof
:err
echo ERREUR pendant l'installation & exit /b 1
