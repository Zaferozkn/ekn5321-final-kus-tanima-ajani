@echo off
chcp 65001 >nul
echo ============================================================
echo  Iki Ajanli Kus Tanima ve Instagram Paylasim Sistemi
echo  Bilgisayar + Ayni Wi-Fi Uzerinden Telefon Erisimi Acik
echo ============================================================
if not exist ".venv\Scripts\streamlit.exe" (
    echo Sanal ortam bulunamadi. Lutfen once KURULUM.bat dosyasini calistirin.
    pause
    exit /b 1
)
.venv\Scripts\streamlit.exe run app.py --server.address 0.0.0.0 --server.port 8501
pause
