import mss
from flask import Flask, Response
import time
import socket
import io
from PIL import Image
import subprocess
import re
import qrcode
import matplotlib.pyplot as plt
import threading

# --- Configuración ---
INTERVALO_SEGUNDOS = 1  # Capturar un frame cada N segundos
PUERTO = 5000
CALIDAD_JPEG = 70  # Calidad del JPEG (1-100)
# ---------------------

app = Flask(__name__)


def mostrar_qr(url):
    """
    Genera un código QR para la URL dada y lo muestra en una ventana.
    """
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(url)
    qr.make(fit=True)

    img = qr.make_image(fill_color="black", back_color="white")

    # Mostrar la imagen con matplotlib
    plt.imshow(img, cmap="gray")
    plt.axis("off")  # No mostrar ejes
    plt.title(f"Escanea para ver el stream en:\n{url}")
    plt.show()


def obtener_ip_local():
    """
    Detecta la IP local en Linux ejecutando el comando 'ip addr'.
    Busca la IP de la interfaz que probablemente esté actuando como hotspot.
    """
    try:
        # Ejecuta el comando 'ip addr' para obtener información de las interfaces de red
        resultado = subprocess.check_output(["ip", "addr"], text=True)

        # Busca todas las direcciones IPv4 en la salida
        ips_encontradas = re.findall(r"inet (\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})", resultado)

        ip_hotspot = None
        for ip in ips_encontradas:
            # Filtra para encontrar IPs que no sean de loopback (127.0.0.1)
            # y que estén en rangos privados comunes para hotspots.
            if not ip.startswith("127."):
                # Prioriza IPs de rangos comunes de hotspots o LANs
                if ip.startswith("192.168.") or ip.startswith("10.") or ip.startswith("172."):
                    ip_hotspot = ip
                    break  # Usa la primera IP válida de hotspot/LAN que encuentre

        if ip_hotspot:
            return ip_hotspot

        # Si no se encontró una IP de hotspot, devuelve la primera IP no-loopback
        for ip in ips_encontradas:
            if not ip.startswith("127."):
                return ip

    except (subprocess.CalledProcessError, FileNotFoundError):
        # Si el comando 'ip' no existe o falla, intenta un método de respaldo
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            # Si todo falla, no se puede determinar la IP.
            # Se devuelve un mensaje para que el usuario la busque manualmente.
            return "IP_NO_ENCONTRADA"

    return "IP_NO_ENCONTRADA"


def generador_frames():
    """
    Un generador que captura la pantalla, la comprime a JPEG
    y la "yieldea" como un frame del stream MJPEG.
    """
    with mss.mss() as sct:
        # Usar monitor[1] que es usualmente el monitor principal
        # monitor[0] es la unión de todos los monitores
        monitor = sct.monitors[1]

        while True:
            # 1. Capturar la pantalla
            sct_img = sct.grab(monitor)

            # 2. Convertir de MSS (BGRA) a PIL (RGB)
            # Usamos "BGRX" para descartar el canal Alfa y agilizar
            img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")

            # 3. Comprimir a JPEG en un buffer en memoria
            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=CALIDAD_JPEG)
            frame = buffer.getvalue()

            # 4. Enviar el frame como parte del stream MJPEG
            # El "boundary=frame" es un separador
            yield (b"--frame\r\n" b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n")

            # 5. Esperar N segundos antes del siguiente frame
            time.sleep(INTERVALO_SEGUNDOS)


@app.route("/")
def index():
    """
    Página HTML simple que muestra el stream.
    """
    # Usamos un poco de CSS para que la imagen ocupe todo
    return f"""
    <html>
        <head>
            <title>Stream de Pantalla Local</title>
        </head>
        <body style="margin:0; padding:0; background-color:#000;">
            <img src="/stream" style="width:100%; height:100%; object-fit:contain;" />
        </body>
    </html>
    """


@app.route("/stream")
def stream():
    """
    El endpoint del stream. Retorna la respuesta del generador.
    """
    return Response(generador_frames(), mimetype="multipart/x-mixed-replace; boundary=frame")


if __name__ == "__main__":
    ip_local = obtener_ip_local()

    if ip_local == "IP_NO_ENCONTRADA":
        print("=============================================")
        print("⚠️  No se pudo detectar la dirección IP local.")
        print("   Asegúrate de estar conectado a una red.")
        print("=============================================")
    else:
        stream_url = f"http://{ip_local}:{PUERTO}"
        print("=============================================")
        print(f"🚀 Servidor de streaming iniciado")
        print(f"   Accede desde otro equipo en tu red local vía:")
        print(f"   {stream_url}")
        print("=============================================")
        print("ℹ️  Mostrando código QR en una ventana...")
        print("   Cierra la ventana del QR para detener el servidor.")

        # Iniciar el servidor Flask en un hilo separado
        # Se usa 'daemon=True' para que el hilo del servidor se cierre
        # cuando el programa principal (la ventana de matplotlib) se cierre.
        server_thread = threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PUERTO, threaded=True), daemon=False)
        server_thread.start()

        # Mostrar el código QR en el hilo principal.
        # plt.show() es bloqueante, por lo que mantendrá el script vivo.
        mostrar_qr(stream_url)
