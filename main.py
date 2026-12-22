import socket
import struct
import threading
import io
from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.uix.camera import Camera
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.utils import platform

if platform == 'android':
    from android.permissions import request_permissions, Permission
    from jnius import autoclass

PUERTO_DESCUBRIMIENTO = 9998

class WebcamMobileApp(App):
    def build(self):
        self.conectado = False
        self.sock = None
        self.pausado = False
        self.cam_index = 0
        self.calidad = "480p"
        self.pcs_encontradas = {}

        if platform == 'android':
            request_permissions([Permission.CAMERA, Permission.INTERNET, Permission.ACCESS_NETWORK_STATE])

        self.root_layout = BoxLayout(orientation='vertical', padding=15, spacing=10)
        self.construir_pantalla_busqueda()

        threading.Thread(target=self.escuchar_pcs, daemon=True).start()
        return self.root_layout

    def construir_pantalla_busqueda(self):
        self.root_layout.clear_widgets()
        self.root_layout.add_widget(Label(text="WEBCAM MÓVIL (SIN INTERNET)", font_size='20sp', bold=True, size_hint_y=0.12))
        
        self.lbl_info = Label(text="Buscando tu laptop en la red local...", font_size='14sp', size_hint_y=0.08)
        self.root_layout.add_widget(self.lbl_info)

        self.input_pass = TextInput(hint_text="Contraseña (si pusiste una en la PC)", multiline=False, password=True, size_hint_y=0.1, font_size='16sp')
        self.root_layout.add_widget(self.input_pass)

        self.lista_pcs_box = BoxLayout(orientation='vertical', spacing=8, size_hint_y=0.7)
        self.root_layout.add_widget(self.lista_pcs_box)

    def escuchar_pcs(self):
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        udp.bind(("", PUERTO_DESCUBRIMIENTO))
        udp.settimeout(1.5)

        while not self.conectado:
            try:
                data, addr = udp.recvfrom(1024)
                msg = data.decode("utf-8")
                if msg.startswith("WEBCAM_PC|"):
                    partes = msg.split("|")
                    nombre, pin, puerto, tiene_pass = partes[1], partes[2], int(partes[3]), partes[4]
                    ip = addr[0]
                    clave = f"{ip}:{puerto}"
                    if clave not in self.pcs_encontradas:
                        self.pcs_encontradas[clave] = (ip, puerto, nombre, pin, tiene_pass)
                        Clock.schedule_once(lambda dt: self.actualizar_lista_botones())
            except:
                pass
        udp.close()

    def actualizar_lista_botones(self):
        self.lista_pcs_box.clear_widgets()
        if not self.pcs_encontradas:
            self.lbl_info.text = "Buscando tu laptop en la red local..."
            return
        self.lbl_info.text = "Toca tu laptop para conectar:"
        for clave, datos in self.pcs_encontradas.items():
            ip, puerto, nombre, pin, tiene_pass = datos
            candado = " [Con Clave]" if tiene_pass == "1" else ""
            btn = Button(
                text=f"{nombre} (Código: {pin}){candado}",
                size_hint_y=None,
                height=65,
                background_color=(0, 0.5, 0.9, 1),
                font_size='16sp',
                bold=True
            )
            btn.bind(on_press=lambda inst, d=datos: self.conectar_a_pc(d))
            self.lista_pcs_box.add_widget(btn)


    def conectar_a_pc(self, datos):
        ip, puerto, nombre, pin, tiene_pass = datos
        clave_usuario = self.input_pass.text.strip()
        self.lbl_info.text = f"Conectando a {nombre}..."

        def proceso_conexion():
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(5.0)
                s.connect((ip, puerto))
                s.sendall((clave_usuario if clave_usuario else "SIN_PASS").encode("utf-8"))
                resp = s.recv(1024).decode("utf-8").strip()

                if resp.startswith("AUTH_OK"):
                    if "|" in resp:
                        self.calidad = resp.split("|")[1]
                    s.settimeout(None)
                    self.sock = s
                    self.conectado = True
                    Clock.schedule_once(lambda dt: self.iniciar_transmision_ui())
                else:
                    Clock.schedule_once(lambda dt: setattr(self.lbl_info, 'text', "Contraseña incorrecta"))
                    s.close()
            except:
                Clock.schedule_once(lambda dt: setattr(self.lbl_info, 'text', "Error al conectar. Revisa el Wi-Fi/USB."))

        threading.Thread(target=proceso_conexion, daemon=True).start()

    def iniciar_transmision_ui(self):
        self.root_layout.clear_widgets()
        res = (640, 480) if self.calidad == "480p" else (1280, 720)
        self.cam = Camera(index=self.cam_index, resolution=res, play=True)
        self.root_layout.add_widget(self.cam)

        btn_salir = Button(text="DESCONECTAR", size_hint_y=0.12, background_color=(0.8, 0.1, 0.1, 1), bold=True)
        btn_salir.bind(on_press=lambda inst: self.desconectar())
        self.root_layout.add_widget(btn_salir)

        threading.Thread(target=self.escuchar_comandos_pc, daemon=True).start()
        Clock.schedule_interval(self.enviar_fotograma, 1.0 / 24.0)

    def enviar_fotograma(self, dt):
        if not self.conectado or self.pausado or not self.cam or not self.cam.texture:
            return
        try:
            tex = self.cam.texture
            buf = io.BytesIO()
            img = CoreImage(tex)
            img.save(buf, fmt='jpg')
            jpg_bytes = buf.getvalue()

            mensaje = struct.pack(">L", len(jpg_bytes)) + jpg_bytes
            self.sock.sendall(mensaje)
        except:
            self.desconectar()

    def escuchar_comandos_pc(self):
        buffer = ""
        while self.conectado:
            try:
                data = self.sock.recv(1024).decode("utf-8")
                if not data:
                    break
                buffer += data
                while "\n" in buffer:
                    cmd, buffer = buffer.split("\n", 1)
                    self.procesar_comando_remoto(cmd.strip())
            except:
                break
        Clock.schedule_once(lambda dt: self.desconectar())

    def procesar_comando_remoto(self, cmd):
        if cmd == "EXIT":
            Clock.schedule_once(lambda dt: self.cerrar_aplicacion_completa())
        elif cmd == "CAM":
            Clock.schedule_once(lambda dt: self.cambiar_camara())
        elif cmd.startswith("FLASH:"):
            estado = cmd.split(":")[1] == "1"
            self.controlar_flash_android(estado)
        elif cmd.startswith("PAUSE:"):
            self.pausado = (cmd.split(":")[1] == "1")

    def cambiar_camara(self):
        if self.cam:
            self.cam.play = False
            self.cam_index = 1 if self.cam_index == 0 else 0
            self.cam.index = self.cam_index
            self.cam.play = True

    def controlar_flash_android(self, encender):
        if platform == 'android':
            try:
                PythonActivity = autoclass('org.kivy.android.PythonActivity')
                Context = autoclass('android.content.Context')
                cam_manager = PythonActivity.mActivity.getSystemService(Context.CAMERA_SERVICE)
                cam_id = cam_manager.getCameraIdList()[0]
                cam_manager.setTorchMode(cam_id, encender)
            except:
                pass

    def desconectar(self):
        if not self.conectado:
            return
        self.conectado = False
        Clock.unschedule(self.enviar_fotograma)
        if self.cam:
            self.cam.play = False
        if self.sock:
            try:
                self.sock.close()
            except:
                pass
        self.pcs_encontradas.clear()
        self.construir_pantalla_busqueda()
        threading.Thread(target=self.escuchar_pcs, daemon=True).start()

    def cerrar_aplicacion_completa(self):
        self.desconectar()
        App.get_running_app().stop()

if __name__ == '__main__':
    WebcamMobileApp().run()
