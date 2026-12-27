@echo off
chcp 65001 >nul
echo ============================================================
echo  Otonom Kus Tanima ve Icerik Uretim Ajani - Kurulum
echo  Akdeniz Universitesi - Veri Analitigi Yuksek Lisans
echo ============================================================
echo.
echo [1/3] Sanal ortam (.venv) olusturuluyor...
python -m venv .venv
if errorlevel 1 (
    echo HATA: Python bulunamadi veya sanal ortam olusturulamadi.
    pause
    exit /b 1
)

echo [2/3] Hafif CPU PyTorch (4 GB VRAM tasma riskini onlemek icin) kuruluyor...
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 (
    echo HATA: pip guncellenemedi. Internet baglantinizi kontrol edin.
    pause
    exit /b 1
)
.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision
if errorlevel 1 (
    echo HATA: PyTorch kurulumu basarisiz oldu.
    pause
    exit /b 1
)

echo [3/3] BioCLIP, Streamlit ve diger kutuphaneler kuruluyor...
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 (
    echo HATA: Bagimliliklarin kurulumu basarisiz oldu.
    pause
    exit /b 1
)

echo.
echo Kurulum basariyla tamamlandi! Uygulamayi baslatmak icin BASLAT.bat dosyasina cift tiklayin.
pause
