@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul

:: ============================================================================
:: SoundController - PyInstaller (.exe) Derleme Betiği
:: Ortam: Windows 11 | Paket Yöneticisi: uv | Çatı: PySide6 + comtypes + pycaw
:: ============================================================================

cd /d "%~dp0"

set "APP_NAME=SoundController"
set "ENTRY_POINT=src\soundcontroller\main.py"
set "ICON_PATH=assets\icons\app.ico"

:: Mod seçimi: --onedir (hızlı açılış, önerilen) veya --onefile (tek dosya)
set "BUILD_MODE=--onefile"
if /i "%~1"=="--onedir" set "BUILD_MODE=--onedir"

echo ==================================================
echo  %APP_NAME% Derleme Baslatiliyor (%BUILD_MODE%)
echo ==================================================

:: 1. On kontroller
where uv >nul 2>&1
if errorlevel 1 (
    echo [HATA] 'uv' bulunamadi. PATH ayarlarini kontrol edin.
    exit /b 1
)

if not exist "%ENTRY_POINT%" (
    echo [HATA] Giris dosyasi bulunamadi: %ENTRY_POINT%
    echo Once Faz 0 / proje iskeletinin olusturuldugundan emin olun.
    exit /b 1
)

:: 2. Bagimliliklari esitle ve PyInstaller'in kurulu oldugundan emin ol
echo [1/4] Bagimliliklar kontrol ediliyor...
uv sync
if errorlevel 1 (
    echo [HATA] uv sync basarisiz oldu.
    exit /b 1
)

uv run python -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [BILGI] PyInstaller dev bagimliligi olarak ekleniyor...
    uv add --dev pyinstaller
    if errorlevel 1 (
        echo [HATA] PyInstaller kurulamadi.
        exit /b 1
    )
)

:: 3. Eski derleme artiklarini temizle
echo [2/4] Eski build ve dist klasorleri temizleniyor...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
if exist "%APP_NAME%.spec" del /f /q "%APP_NAME%.spec"

:: 4. Dinamik argumanlari hazirla (ikon ve assets varsa ekle)
set "ICON_ARG="
if exist "%ICON_PATH%" (
    set "ICON_ARG=--icon=%ICON_PATH%"
) else (
    echo [UYARI] %ICON_PATH% bulunamadi, varsayilan ikon kullanilacak.
)

set "DATA_ARG="
if exist "assets" (
    set "DATA_ARG=--add-data=assets;assets"
)

:: 5. PyInstaller derlemesini calistir
echo [3/4] PyInstaller ile paketleniyor...
uv run pyinstaller ^
    --noconfirm ^
    --clean ^
    --windowed ^
    %BUILD_MODE% ^
    --name "%APP_NAME%" ^
    --paths "src" ^
    %ICON_ARG% ^
    %DATA_ARG% ^
    --collect-all "pycaw" ^
    --collect-all "comtypes" ^
    --hidden-import "comtypes.stream" ^
    --hidden-import "win32timezone" ^
    --exclude-module "tkinter" ^
    --exclude-module "matplotlib" ^
    --exclude-module "PySide6.QtWebEngineCore" ^
    --exclude-module "PySide6.QtWebEngineWidgets" ^
    --exclude-module "PySide6.Qt3DCore" ^
    --exclude-module "PySide6.QtQuick" ^
    "%ENTRY_POINT%"

if errorlevel 1 (
    echo.
    echo [HATA] Derleme sirasinda bir sorun olustu!
    exit /b 1
)

echo.
echo [4/4] Derleme basariyla tamamlandi!
if "%BUILD_MODE%"=="--onefile" (
    echo Cikti: %cd%\dist\%APP_NAME%.exe
) else (
    echo Cikti: %cd%\dist\%APP_NAME%\%APP_NAME%.exe
)
echo ==================================================
pause