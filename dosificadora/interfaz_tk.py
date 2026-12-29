import tkinter as tk
from tkinter import ttk, messagebox
import os
from queue import Empty

from .arduino_virtual import ConexionArduinoVirtual
from .carro import Carro
from .conexion_serial import ConexionSerial, EstadoConexion, PUERTO_PREDETERMINADO
from .pagos import EstadoPago, OperacionPago, PRODUCTOS, StripeCheckout
from .sistema_agua import SistemaAgua
from .interfaz_dosificacion import PanelDosificacion


try:
    from PIL import Image, ImageTk
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False


ADMIN_PIN = "123"


# Identidad de Marca - Máquina de Proteína
COMPANY_NAME = "UKUMARI"
COMPANY_SLOGAN = "BEAR AND PROUD  •  Estación Dispensadora de Proteína"
LOGO_PATH = os.path.expanduser("~/logo.png")


# Paleta inspirada en el Logo UKUMARI (Negro Carbón + Verde Lima Neón + Blanco)
BG_MAIN = "#F3F6F4"          # Fondo blanco grisáceo limpio
BG_CARD = "#FFFFFF"          # Tarjetas blancas
HEADER_DARK = "#0D110F"      # Negro carbón del trazo del logo
PRIMARY = "#2E8B1A"          # Verde intenso legible en botones con texto blanco
PRIMARY_DARK = "#174D0B"     # Verde oscuro para textos y bordes activos
NEON_GREEN = "#68E01B"       # Verde lima vibrante exacto al rostro del oso
NEON_SOFT = "#E7F9DC"        # Verde lima muy suave para tarjetas en espera
ACCENT_WATER = "#0284C7"     # Azul agua cristalina (dosificación líquida)
SUCCESS = "#16A34A"          # Verde activo
DANGER = "#DC2626"           # Rojo paro de emergencia
TEXT_DARK = "#111815"        # Texto oscuro de alto contraste
TEXT_MUTED = "#4B5E54"       # Texto secundario
BORDER_COLOR = "#C8D6CE"     # Borde sutil




# Interfaz de escritorio original; mantiene las vistas de cliente y mantenimiento.
class BandaDualApp:
    def __init__(self, root, *, arduino_virtual=False):
        self.root = root
        self.root.title(f"{COMPANY_NAME} - BEAR AND PROUD")
        self.root.geometry("800x480")
        self.root.configure(bg=BG_MAIN)
        self.root.attributes("-fullscreen", True)
        self.root.bind("<Escape>", lambda e: self.root.attributes("-fullscreen", False))

        self.arduino_virtual = arduino_virtual
        if arduino_virtual:
            self.root.title(f"{self.root.title()} — Arduino virtual")
        clase_conexion = ConexionArduinoVirtual if arduino_virtual else ConexionSerial
        self.conexion = clase_conexion(self.process_line, self.update_connection, self.write_terminal)
        self.pago = None
        self.pedido_en_curso = False
        self.cerrando = False
        self.carro = Carro(self.enviar_banda)
        self.agua = SistemaAgua(self.enviar_banda)
        self.pwm_var = tk.IntVar(value=135)
        self.auto_return_var = tk.BooleanVar(value=True)
        self.stripe_enabled_var = tk.BooleanVar(value=not arduino_virtual)
        self.pending_speed_job = None
        self.current_view = "USER"
        self.logo_img = None

        self.load_company_logo()

        self.container = tk.Frame(self.root, bg=BG_MAIN)
        self.container.pack(fill="both", expand=True)

        self.user_frame = tk.Frame(self.container, bg=BG_MAIN)
        self.admin_frame = tk.Frame(self.container, bg=BG_MAIN)

        self.build_user_ui()
        self.build_admin_ui()

        self.show_user_view()
        self.refresh_ports()
        self.update_connection(EstadoConexion.DESCONECTADO, "")
        self.poll_job = self.root.after(50, self.poll_connection)
        self.auto_connect_job = self.root.after(500, self.auto_connect)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def load_company_logo(self):
        if not os.path.exists(LOGO_PATH):
            return
        try:
            if PIL_AVAILABLE:
                img = Image.open(LOGO_PATH)
                # Logo más grande (64px de alto) para que destaque claramente
                target_h = 64
                ratio = target_h / float(img.height)
                target_w = max(1, int(float(img.width) * ratio))
                img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
                self.logo_img = ImageTk.PhotoImage(img)
            else:
                raw_img = tk.PhotoImage(file=LOGO_PATH)
                if raw_img.height() > 68:
                    factor = max(1, raw_img.height() // 64)
                    raw_img = raw_img.subsample(factor, factor)
                self.logo_img = raw_img
        except Exception as e:
            print(f"No se pudo cargar el logo: {e}")
            self.logo_img = None

    # ==================================================
    # NAVEGACIÓN ENTRE VISTAS Y TECLADO PIN
    # ==================================================
    def show_user_view(self):
        self.admin_frame.pack_forget()
        self.user_frame.pack(fill="both", expand=True)
        self.current_view = "USER"

    def show_admin_view(self):
        self.user_frame.pack_forget()
        self.admin_frame.pack(fill="both", expand=True)
        self.current_view = "ADMIN"

    # Solicita el PIN de administrador antes de cambiar a la vista de mantenimiento.
    def open_pin_dialog(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("Acceso Administrador")
        dialog.geometry("320x400")
        dialog.configure(bg=BG_CARD)
        dialog.transient(self.root)
        dialog.grab_set()

        dialog.update_idletasks()
        x = (self.root.winfo_screenwidth() // 2) - 160
        y = (self.root.winfo_screenheight() // 2) - 200
        dialog.geometry(f"+{x}+{y}")

        tk.Label(
            dialog, text=f"{COMPANY_NAME} — PIN Admin",
            font=("Arial", 12, "bold"), bg=BG_CARD, fg=HEADER_DARK
        ).pack(pady=(15, 5))

        pin_var = tk.StringVar(value="")
        display_var = tk.StringVar(value="○ ○ ○")

        lbl_display = tk.Label(
            dialog, textvariable=display_var,
            font=("Arial", 20, "bold"), bg=NEON_SOFT, fg=PRIMARY_DARK,
            width=12, pady=8, relief="flat"
        )
        lbl_display.pack(pady=10)

        lbl_error = tk.Label(dialog, text="", font=("Arial", 9, "bold"), bg=BG_CARD, fg=DANGER)
        lbl_error.pack()

        def update_display():
            entered = pin_var.get()
            dots = " ".join(["●"] * len(entered) + ["○"] * max(0, 3 - len(entered)))
            display_var.set(dots)

        def press_digit(d):
            if len(pin_var.get()) < 6:
                pin_var.set(pin_var.get() + str(d))
                lbl_error.config(text="")
                update_display()

        def clear_pin():
            pin_var.set("")
            lbl_error.config(text="")
            update_display()

        def verify_pin():
            if pin_var.get() == ADMIN_PIN:
                dialog.destroy()
                self.show_admin_view()
            else:
                lbl_error.config(text="PIN incorrecto. Intente de nuevo.")
                pin_var.set("")
                update_display()

        update_display()

        pad = tk.Frame(dialog, bg=BG_CARD)
        pad.pack(pady=10)

        buttons = [
            ("1", 0, 0), ("2", 0, 1), ("3", 0, 2),
            ("4", 1, 0), ("5", 1, 1), ("6", 1, 2),
            ("7", 2, 0), ("8", 2, 1), ("9", 2, 2),
            ("Borrar", 3, 0), ("0", 3, 1), ("Entrar", 3, 2)
        ]

        for text, r, c in buttons:
            if text == "Borrar":
                cmd = clear_pin
                bg_btn, fg_btn = "#E2E8F0", TEXT_DARK
            elif text == "Entrar":
                cmd = verify_pin
                bg_btn, fg_btn = PRIMARY, "white"
            else:
                cmd = lambda d = text: press_digit(d)
                bg_btn, fg_btn = NEON_SOFT, PRIMARY_DARK

            tk.Button(
                pad, text=text, command=cmd,
                font=("Arial", 12, "bold"), width=6, height=2,
                bg=bg_btn, fg=fg_btn, relief="flat", cursor="hand2"
            ).grid(row=r, column=c, padx=5, pady=5)

        tk.Button(
            dialog, text="Cancelar", command=dialog.destroy,
            font=("Arial", 10), bg=BG_CARD, fg=TEXT_MUTED, relief="flat"
        ).pack(pady=5)

    # ==================================================
    # 1. INTERFAZ DE USUARIO (MÁQUINA DE PROTEÍNA UKUMARI)
    # ==================================================
    def build_user_ui(self):
        # Barra superior amplia en Negro Carbón con acento Verde Neón
        header = tk.Frame(self.user_frame, bg=HEADER_DARK, height=82)
        header.pack(fill="x")
        header.pack_propagate(False)

        neon_bar = tk.Frame(self.user_frame, bg=NEON_GREEN, height=4)
        neon_bar.pack(fill="x")

        brand_frame = tk.Frame(header, bg=HEADER_DARK)
        brand_frame.pack(side="left", padx=16, pady=6)

        if self.logo_img:
            logo_box = tk.Label(
                brand_frame, image=self.logo_img,
                bg="white", padx=4, pady=2
            )
            logo_box.pack(side="left", padx=(0, 14))

        title_stack = tk.Frame(brand_frame, bg=HEADER_DARK)
        title_stack.pack(side="left")

        tk.Label(
            title_stack, text=COMPANY_NAME,
            font=("Arial", 20, "bold"), bg=HEADER_DARK, fg="white"
        ).pack(anchor="w")

        tk.Label(
            title_stack, text=COMPANY_SLOGAN,
            font=("Arial", 10, "bold"), bg=HEADER_DARK, fg=NEON_GREEN
        ).pack(anchor="w")

        tk.Button(
            header, text="Admin", command=self.open_pin_dialog,
            font=("Arial", 10, "bold"), bg="white", fg=HEADER_DARK,
            padx=14, pady=6, relief="flat", cursor="hand2"
        ).pack(side="right", padx=15)

        self.user_conn_badge = tk.Label(
            header, text="● Conectando...",
            font=("Arial", 9, "bold"), bg=PRIMARY, fg="white", padx=12, pady=5
        )
        self.user_conn_badge.pack(side="right", padx=8)

        # Tarjeta de estado principal y dosificación líquida
        status_card = tk.Frame(
            self.user_frame, bg=BG_CARD,
            highlightbackground=BORDER_COLOR, highlightthickness=1
        )
        status_card.pack(fill="x", padx=20, pady=(10, 6))

        self.user_status_lbl = tk.Label(
            status_card, text="COLOQUE SU SHAKER EN INICIO (ESTACIÓN 5)",
            font=("Arial", 13, "bold"), bg=BG_CARD, fg=HEADER_DARK, pady=10
        )
        self.user_status_lbl.pack(side="left", padx=18, expand=True, fill="x")

        self.user_pump_badge = tk.Label(
            status_card, text="[AGUA] BASE AGUA: LISTA",
            font=("Arial", 10, "bold"), bg=NEON_SOFT, fg=PRIMARY_DARK,
            padx=16, pady=9
        )
        self.user_pump_badge.pack(side="right", padx=14, pady=6)

        # Indicador visual de etapas de preparación
        steps_card = tk.Frame(
            self.user_frame, bg=BG_CARD,
            highlightbackground=BORDER_COLOR, highlightthickness=1
        )
        steps_card.pack(fill="x", padx=20, pady=5)

        tk.Label(
            steps_card, text="ETAPAS DE PREPARACIÓN DEL BATIDO",
            font=("Arial", 9, "bold"), bg=BG_CARD, fg=TEXT_MUTED
        ).pack(anchor="w", padx=15, pady=(6, 3))

        steps_row = tk.Frame(steps_card, bg=BG_CARD)
        steps_row.pack(fill="x", padx=15, pady=(0, 9))

        self.step_labels = {}
        steps_def = [
            ("STEP_5", f"1. Base Líquida\nEst. 5 (Agua {self.agua.DURACION_S}s)"),
            ("STEP_WORK", "2. Dosificación\nProteína Elegida"),
            ("STEP_1", "3. Entrega Final\nEstación 1"),
            ("STEP_RET", "4. Retorno\na Inicio (Est. 5)")
        ]

        for key, label_text in steps_def:
            lbl = tk.Label(
                steps_row, text=label_text,
                font=("Arial", 9, "bold"), bg=NEON_SOFT, fg=PRIMARY_DARK,
                width=16, pady=8
            )
            lbl.pack(side="left", expand=True, fill="x", padx=4)
            self.step_labels[key] = lbl

        # Panel central de selección de proteína / estación
        action_card = tk.Frame(
            self.user_frame, bg=BG_CARD,
            highlightbackground=BORDER_COLOR, highlightthickness=1
        )
        action_card.pack(fill="both", expand=True, padx=20, pady=5)

        tk.Label(
            action_card, text="SELECCIONE SU DOSIS DE PROTEÍNA PARA INICIAR",
            font=("Arial", 11, "bold"), bg=BG_CARD, fg=TEXT_DARK
        ).pack(pady=(8, 4))

        stations_btn_row = tk.Frame(action_card, bg=BG_CARD)
        stations_btn_row.pack(expand=True, fill="x", padx=20)

        for estacion, producto in PRODUCTOS.items():
            main_t = f"ESTACIÓN {estacion}"
            sabor = producto.nombre.split(" (", 1)[0].replace("Batido ", "")
            sub_t = f"{sabor}  •  {producto.precio}"
            btn = tk.Button(
                stations_btn_row,
                text=f"{main_t}\n{sub_t}",
                font=("Arial", 13, "bold"),
                bg=PRIMARY, fg="white",
                activebackground=HEADER_DARK, activeforeground=NEON_GREEN,
                height=3, relief="flat", cursor="hand2",
                command=lambda n=estacion: self.handle_station_click(n)
            )
            btn.pack(side="left", expand=True, fill="x", padx=10)

        # Barra inferior de seguridad y retorno a inicio
        bottom_bar = tk.Frame(self.user_frame, bg=BG_MAIN)
        bottom_bar.pack(fill="x", padx=20, pady=(5, 12))

        tk.Button(
            bottom_bar, text="LLEVAR SHAKER A INICIO (EST. 5)",
            font=("Arial", 11, "bold"), bg="white", fg=HEADER_DARK,
            highlightbackground=PRIMARY, highlightthickness=2,
            padx=20, pady=10, relief="flat", cursor="hand2",
            command=self.carro.llevar_a_inicio
        ).pack(side="left", expand=True, fill="x", padx=(0, 10))

        tk.Button(
            bottom_bar, text="[STOP] PARO DE EMERGENCIA",
            font=("Arial", 11, "bold"), bg=DANGER, fg="white",
            activebackground="#991B1B", activeforeground="white",
            padx=25, pady=10, relief="flat", cursor="hand2",
            command=self.carro.detener
        ).pack(side="right", expand=True, fill="x", padx=(10, 0))

    # Valida la selección de estación y prepara la solicitud de pago.
    def handle_station_click(self, estacion):
        if self.pago is not None or self.cerrando:
            return
        if self.pedido_en_curso or self.panel_dosificacion.ocupado:
            messagebox.showinfo("Máquina ocupada", "Espera a que termine la preparación o el ensayo de mantenimiento.", parent=self.root)
            return
        if self.conexion.estado is not EstadoConexion.CONECTADO:
            messagebox.showwarning("Máquina desconectada", "Conecta el Arduino desde Admin.", parent=self.root)
            return
        if not self.stripe_enabled_var.get():
            self.iniciar_pedido(estacion)
            return
        try:
            checkout = StripeCheckout(arduino_virtual=self.arduino_virtual)
            import qrcode
            from PIL import ImageTk
        except ImportError:
            messagebox.showerror("Pago QR", "Instala las dependencias de requirements.txt.", parent=self.root)
            return
        except ValueError as error:
            messagebox.showerror("Pago QR", str(error), parent=self.root)
            return

        producto = PRODUCTOS[estacion]
        self.pago = OperacionPago(checkout, producto)
        win = tk.Toplevel(self.root)
        win.title(f"Pago QR - {COMPANY_NAME}")
        win.transient(self.root)
        x = max(0, self.root.winfo_rootx() + (self.root.winfo_width() - 380) // 2)
        y = max(0, self.root.winfo_rooty() + (self.root.winfo_height() - 430) // 2)
        win.geometry(f"380x430+{x}+{y}")
        win.configure(bg=BG_CARD)
        win.grab_set()

        tk.Label(
            win, text=f"{COMPANY_NAME}  •  PAGO CON QR",
            font=("Arial", 11, "bold"), bg=HEADER_DARK, fg=NEON_GREEN, pady=12,
        ).pack(fill="x")
        tk.Label(
            win, text=producto.nombre, font=("Arial", 12, "bold"), bg=BG_CARD, fg=TEXT_DARK,
        ).pack(pady=(12, 2))
        tk.Label(
            win, text=f"Total a Pagar: {producto.precio} USD",
            font=("Arial", 16, "bold"), bg=BG_CARD, fg=PRIMARY,
        ).pack(pady=(0, 8))
        qr = tk.Label(win, text="Generando código QR...", bg=BG_CARD, fg=TEXT_MUTED)
        qr.pack(expand=True)
        estado = tk.Label(
            win, text="Conectando con Stripe...", bg=NEON_SOFT, fg=PRIMARY_DARK, pady=6,
        )
        estado.pack(fill="x", padx=20, pady=6)

        def cancelar():
            self.pago.cancelar()
            qr.config(image="", text="")
            estado.config(text="Cerrando la sesión de pago...")
            boton_cancelar.config(state="disabled")

        def revisar_pago():
            try:
                evento, valor = self.pago.mensajes.get_nowait()
            except Empty:
                if self.pago.cancelado.is_set():
                    cancelar()
                self.root.after(100, revisar_pago)
                return

            if evento == "fin":
                cancelado = self.pago.cancelado.is_set()
                self.pago = None
                win.destroy()
                self.finalizar_pago(estacion, *valor, cancelado=cancelado)
                if self.cerrando:
                    self.cerrar_ventana()
                return

            if not self.pago.cancelado.is_set():
                codigo = qrcode.QRCode(box_size=1, border=4)
                codigo.add_data(valor)
                codigo.make(fit=True)
                codigo.box_size = max(1, 245 // (codigo.modules_count + 8))
                qr.image = ImageTk.PhotoImage(codigo.make_image().get_image())
                qr.config(image=qr.image, text="")
                estado.config(text="Escanea el QR con tu celular para pagar")
            self.root.after(100, revisar_pago)

        boton_cancelar = tk.Button(
            win, text="Cancelar Operación", command=cancelar, relief="flat",
            bg="#E2E8F0", fg=TEXT_DARK, padx=16, pady=6,
        )
        boton_cancelar.pack(pady=(4, 14))
        win.protocol("WM_DELETE_WINDOW", cancelar)
        self.pago.iniciar()
        self.root.after(100, revisar_pago)

    # Inicia el pedido y coordina la operación de pago con el flujo de transporte.
    def iniciar_pedido(self, estacion):
        return self.carro.iniciar_pedido(estacion)

    # Procesa el resultado del pago antes de autorizar un pedido o cancelar su preparación.
    def finalizar_pago(self, estacion, sesion_id, estado, detalle_error="", *, cancelado):
        if estado is EstadoPago.PAGADO:
            self.write_terminal(f"Pago confirmado ({PRODUCTOS[estacion].precio}). Sesión {sesion_id}")
            if not cancelado and not self.cerrando and self.iniciar_pedido(estacion):
                return
            mensaje = "Pago confirmado, pero no se inició la preparación. Solicita asistencia."
        elif estado is EstadoPago.INCIERTO:
            mensaje = "No se pudo confirmar el estado del pago. Solicita asistencia antes de volver a pagar."
        elif estado is EstadoPago.ERROR:
            mensaje = "No se pudo abrir Stripe Checkout. Revisa la configuración y la conexión."
            if detalle_error:
                mensaje = f"No se pudo abrir Stripe Checkout.\n\n{detalle_error}"
        else:
            if not cancelado:
                messagebox.showinfo("Pago QR", "El código QR ha expirado.", parent=self.root)
            return
        self.write_terminal(f"{mensaje} {sesion_id}".rstrip())
        if sesion_id:
            mensaje += f"\nReferencia: {sesion_id}"
        messagebox.showwarning("Pago QR", mensaje, parent=self.root)

    def highlight_step(self, active_key):
        for key, lbl in self.step_labels.items():
            if key == active_key:
                lbl.config(bg=NEON_GREEN, fg=HEADER_DARK)
            else:
                lbl.config(bg=NEON_SOFT, fg=PRIMARY_DARK)

    # ==================================================
    # 2. INTERFAZ DE ADMINISTRADOR (MANTENIMIENTO)
    # ==================================================
    def build_admin_ui(self):
        # Cabecera y conexión compactas; dejan altura útil a las cuatro pestañas.
        style = ttk.Style(self.root)
        style.configure("Admin.TNotebook", background=BG_MAIN, borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("Admin.TNotebook.Tab", font=("Arial", 11, "bold"), padding=(16, 8),
                        foreground=TEXT_MUTED, background="#E1E9E2")
        style.map("Admin.TNotebook.Tab", foreground=[("selected", PRIMARY_DARK)],
                  background=[("selected", BG_CARD), ("active", NEON_SOFT)])
        style.configure("Admin.TCombobox", padding=(4, 3))

        header = tk.Frame(self.admin_frame, bg=HEADER_DARK, height=46)
        header.pack(fill="x")
        header.pack_propagate(False)
        brand = tk.Frame(header, bg=HEADER_DARK)
        brand.pack(side="left", padx=12)
        tk.Label(brand, text=COMPANY_NAME, font=("Arial", 14, "bold"), bg=HEADER_DARK,
                 fg=NEON_GREEN).pack(side="left")
        tk.Label(brand, text="  /  Administrador", font=("Arial", 11), bg=HEADER_DARK,
                 fg="#E5EEE6").pack(side="left")
        tk.Button(header, text="← Usuario", command=self.show_user_view,
                  font=("Arial", 10, "bold"), bg=BG_CARD, fg=HEADER_DARK, padx=10, pady=5,
                  relief="flat", cursor="hand2").pack(side="right", padx=(6, 10))
        tk.Button(header, text="■ DETENER TODO", command=self.carro.detener,
                  font=("Arial", 11, "bold"), bg=DANGER, fg="white", activebackground="#991B1B",
                  activeforeground="white", relief="flat", padx=12, pady=5,
                  cursor="hand2").pack(side="right")

        # Un estado inequívoco y una única barra de conexión, sin panel adicional.
        conn = tk.Frame(self.admin_frame, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_COLOR)
        conn.pack(fill="x", padx=8, pady=(7, 6))
        tk.Label(conn, text="Puerto", bg=BG_CARD, fg=TEXT_DARK, font=("Arial", 10, "bold")).grid(
            row=0, column=0, padx=(8, 4), pady=4)
        self.port_box = ttk.Combobox(conn, state="readonly", width=13, style="Admin.TCombobox")
        self.port_box.grid(row=0, column=1, padx=3, pady=4)
        tk.Button(conn, text="Buscar", command=self.refresh_ports, bg=NEON_SOFT, fg=PRIMARY_DARK,
                  font=("Arial", 10, "bold"), relief="flat", padx=8, pady=4).grid(row=0, column=2, padx=3)
        self.connect_btn = tk.Button(conn, text="Conectar", command=self.toggle_connection, bg=PRIMARY,
                                     fg="white", font=("Arial", 10, "bold"), relief="flat", padx=8, pady=4)
        self.connect_btn.grid(row=0, column=3, padx=3)
        self.connection_status = tk.Label(conn, text="Desconectado", bg=BG_CARD, fg=TEXT_MUTED,
                                          font=("Arial", 10, "bold"), anchor="w")
        self.connection_status.grid(row=0, column=4, sticky="ew", padx=8)
        conn.columnconfigure(4, weight=1)
        ttk.Checkbutton(conn, text="Cobro QR", variable=self.stripe_enabled_var).grid(row=0, column=5, padx=(4, 9))

        notebook = ttk.Notebook(self.admin_frame, style="Admin.TNotebook")
        notebook.pack(fill="both", expand=True, padx=8, pady=(0, 5))
        banda_tab = tk.Frame(notebook, bg=BG_MAIN)
        notebook.add(banda_tab, text="Banda y agua")

        # Las cinco estaciones se reparten el ancho disponible, sin exigir un ancho fijo.
        stations = tk.Frame(banda_tab, bg=BG_MAIN)
        stations.pack(fill="x", padx=8, pady=(8, 6))
        self.sensor_widgets = {}
        for col, (st_num, title) in enumerate(((5, "5 · Agua"), (4, "4 · Preparación"),
                                              (3, "3 · Preparación"), (2, "2 · Preparación"),
                                              (1, "1 · Entrega"))):
            stations.columnconfigure(col, weight=1, uniform="estaciones")
            lbl = tk.Label(stations, text=f"{title}\n—", bg="#E4EAE5", fg=TEXT_MUTED,
                         font=("Arial", 10, "bold"), pady=9, anchor="center",
                         highlightthickness=1, highlightbackground=BORDER_COLOR)
            lbl.grid(row=0, column=col, sticky="nsew", padx=(0, 5 if col < 4 else 0))
            self.sensor_widgets[st_num] = (lbl, title)

        controles = tk.Frame(banda_tab, bg=BG_MAIN)
        controles.pack(fill="x", padx=8, pady=(0, 6))
        controles.columnconfigure(0, weight=3)
        controles.columnconfigure(1, weight=2)
        motor = tk.Frame(controles, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_COLOR)
        motor.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(motor, text="Movimiento de banda", font=("Arial", 11, "bold"), bg=BG_CARD, fg=TEXT_DARK).pack(
            anchor="w", padx=10, pady=(8, 2))
        speed_row = tk.Frame(motor, bg=BG_CARD)
        speed_row.pack(fill="x", padx=8)
        tk.Label(speed_row, text="PWM", bg=BG_CARD, fg=TEXT_MUTED, font=("Arial", 10, "bold")).pack(side="left")
        self.speed_scale = tk.Scale(speed_row, from_=0, to=255, orient="horizontal", variable=self.pwm_var,
                                  length=140, bg=BG_CARD, troughcolor=NEON_SOFT, highlightthickness=0,
                                  command=self.on_slider_change, font=("Arial", 10))
        self.speed_scale.pack(side="left", fill="x", expand=True, padx=5)
        manual_row = tk.Frame(motor, bg=BG_CARD)
        manual_row.pack(fill="x", padx=8, pady=(1, 9))
        for txt, accion in (("← Est. 5", self.carro.regresar), ("→ Est. 1", self.carro.avanzar),
                           ("Invertir", self.carro.invertir)):
            tk.Button(manual_row, text=txt, command=accion, bg=NEON_SOFT, fg=PRIMARY_DARK,
                      font=("Arial", 10, "bold"), padx=6, pady=5, relief="flat").pack(
                          side="left", expand=True, fill="x", padx=2)
        operation = tk.Frame(controles, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_COLOR)
        operation.grid(row=0, column=1, sticky="nsew")
        tk.Label(operation, text="Agua y retorno", font=("Arial", 11, "bold"), bg=BG_CARD, fg=TEXT_DARK).pack(
            anchor="w", padx=10, pady=(8, 3))
        ttk.Checkbutton(operation, text="Retorno automático a Est. 5", variable=self.auto_return_var,
                        command=self.toggle_auto_return).pack(anchor="w", padx=8, pady=3)
        tk.Button(operation, text=f"Probar bomba · {self.agua.DURACION_S}s", command=self.agua.probar,
                  bg=ACCENT_WATER, fg="white", font=("Arial", 10, "bold"), padx=8, pady=6,
                  relief="flat").pack(fill="x", padx=8, pady=(3, 8))

        monitor = tk.Frame(banda_tab, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_COLOR)
        monitor.pack(fill="both", expand=True, padx=8, pady=(0, 7))
        tk.Label(monitor, text="Consola Arduino", font=("Arial", 11, "bold"), bg=BG_CARD,
                 fg=TEXT_DARK).pack(anchor="w", padx=10, pady=(5, 2))
        console = tk.Frame(monitor, bg=BG_CARD)
        console.pack(fill="both", expand=True, padx=8, pady=(0, 7))
        self.terminal = tk.Text(console, height=3, state="disabled", bg="#F1F5F2",
                              fg=TEXT_DARK, font=("Consolas", 10), relief="flat", wrap="word")
        scrollbar = ttk.Scrollbar(console, orient="vertical", command=self.terminal.yview)
        self.terminal.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.terminal.pack(side="left", fill="both", expand=True)
        self.panel_dosificacion = PanelDosificacion(
            notebook, self.conexion.enviar, self.permitir_dosificacion, virtual=self.arduino_virtual,
        )

    # Indica si el banco puede reservar actuadores sin interferir con el transporte.
    def permitir_dosificacion(self):
        return (not self.pedido_en_curso and self.pago is None
                and not self.cerrando
                and self.conexion.estado is EstadoConexion.CONECTADO)

    def enviar_banda(self, comando):
        panel = getattr(self, "panel_dosificacion", None)
        if comando == "STOP":
            if panel is not None:
                panel.preparar_paro_global()
            if self.pago is not None:
                self.pago.cancelar()
            return self.conexion.enviar(comando)
        inicio = comando in ("HOME", "FORWARD", "REVERSE", "PUMP") or comando.startswith("RUN ")
        if inicio and ((panel is not None and panel.ocupado) or self.pago is not None):
            self.write_terminal("Banda: espera a que finalice el ensayo de dosificación o el pago.")
            return False
        if inicio and self.pedido_en_curso:
            self.write_terminal("Banda: espera a que termine la operación actual o usa STOP.")
            return False
        enviado = self.conexion.enviar(comando)
        if enviado and inicio:
            self.pedido_en_curso = True
        return enviado

    def refresh_ports(self):
        seleccionado = self.port_box.get()
        ports = self.conexion.listar_puertos()
        self.port_box["values"] = ports
        if seleccionado in ports:
            self.port_box.set(seleccionado)
        elif PUERTO_PREDETERMINADO in ports:
            self.port_box.set(PUERTO_PREDETERMINADO)
        else:
            self.port_box.set(ports[0] if ports else "")

    def toggle_connection(self):
        if self.auto_connect_job is not None:
            self.root.after_cancel(self.auto_connect_job)
            self.auto_connect_job = None
        if self.conexion.estado in (
            EstadoConexion.CONECTADO, EstadoConexion.CONECTANDO,
            EstadoConexion.RECONECTANDO,
        ):
            self.carro.detener()
            self.conexion.desconectar()
        else:
            self.conexion.conectar(self.port_box.get())

    def auto_connect(self):
        self.auto_connect_job = None
        if not self.cerrando and self.conexion.estado is EstadoConexion.DESCONECTADO:
            self.conexion.conectar(self.port_box.get(), automatico=True)

    # Refleja el estado serie y habilita o bloquea los controles de conexión.
    def update_connection(self, estado, detalle):
        conectado = estado is EstadoConexion.CONECTADO
        transitorio = estado in (EstadoConexion.CONECTANDO, EstadoConexion.RECONECTANDO)
        color = SUCCESS if conectado else "#D97706" if transitorio else DANGER
        etiqueta = estado.value
        if conectado or transitorio:
            etiqueta += " (Virtual)" if self.arduino_virtual else f" ({detalle})"
        self.connection_status.config(text=etiqueta, fg=color)
        self.connect_btn.config(
            text="Desconectar" if conectado or transitorio else "Conectar",
            bg=DANGER if conectado or transitorio else PRIMARY,
        )
        self.port_box.config(state="disabled" if conectado or transitorio else "readonly")
        self.user_conn_badge.config(
            text="● Sistema Conectado" if conectado else f"● {estado.value}",
            bg=PRIMARY if conectado else color,
        )
        if conectado:
            self.carro.fijar_velocidad(self.pwm_var.get())
            self.carro.fijar_retorno(self.auto_return_var.get())
        if not conectado:
            if self.pago is not None:
                self.pago.cancelar()
            self.cancel_speed_job()
            self.carro.sensores_ir.clear()
            for lbl, title in self.sensor_widgets.values():
                lbl.config(text=f"{title}\n—", bg="#E4EAE5", fg=TEXT_MUTED)
        self.panel_dosificacion.conexion(self.conexion.estado is EstadoConexion.CONECTADO)
        if estado is EstadoConexion.ERROR:
            messagebox.showerror("Error de Conexión", detalle, parent=self.root)

    # Sondea periódicamente la conexión sin bloquear el hilo de Tkinter.
    def poll_connection(self):
        try:
            self.conexion.sondear()
            self.panel_dosificacion.poll()
        except (OSError, ValueError) as error:
            self.carro.detener()
            self.write_terminal(f"Error en el panel técnico: {error}")
        finally:
            self.poll_job = self.root.after(50, self.poll_connection)

    def toggle_auto_return(self):
        self.carro.fijar_retorno(self.auto_return_var.get())

    def cancel_speed_job(self):
        if self.pending_speed_job is not None:
            self.root.after_cancel(self.pending_speed_job)
            self.pending_speed_job = None

    def on_slider_change(self, _=None):
        self.cancel_speed_job()
        if self.conexion.estado is EstadoConexion.CONECTADO:
            self.pending_speed_job = self.root.after(100, self.apply_speed)

    # Envía el PWM elegido al controlador del transporte.
    def apply_speed(self):
        self.pending_speed_job = None
        self.carro.fijar_velocidad(self.pwm_var.get())

    # Actualiza la interfaz a partir de la telemetría y los eventos del firmware.
    def process_line(self, line):
        if line.startswith("DOSIF "):
            self.panel_dosificacion.recibir(line.removeprefix("DOSIF "))
            return
        if self.carro.actualizar_sensores(line):
            for estacion, detectado in self.carro.sensores_ir.items():
                lbl, title = self.sensor_widgets[estacion]
                estado = "DETECTADO" if detectado else "LIBRE"
                lbl.config(text=f"{title}\n{estado}", bg=PRIMARY_DARK if detectado else "#E4EAE5", fg="white" if detectado else TEXT_MUTED)
            return

        self.write_terminal(line)

        bomba_encendida = self.agua.estado_bomba(line)
        if bomba_encendida:
            self.pedido_en_curso = True
            self.user_pump_badge.config(text="[AGUA] SIRVIENDO AGUA...", bg=ACCENT_WATER, fg="white")
            self.user_status_lbl.config(text=f"SIRVIENDO BASE DE AGUA EN ESTACIÓN 5 ({self.agua.DURACION_S}s)...", fg=ACCENT_WATER)
            self.highlight_step("STEP_5")
            return

        if bomba_encendida is False:
            self.user_pump_badge.config(text="[AGUA] BASE AGUA: LISTA", bg=NEON_SOFT, fg=PRIMARY_DARK)
            if "prueba manual finalizada" in line:
                self.pedido_en_curso = False
                self.highlight_step(None)
                self.user_status_lbl.config(text="PRUEBA DE AGUA FINALIZADA", fg=SUCCESS)

        if "Avanzando de 5" in line or "LLEGADO A ESTACION 4" in line or "LLEGADO A ESTACION 3" in line or "LLEGADO A ESTACION 2" in line:
            self.pedido_en_curso = True
            self.highlight_step("STEP_WORK")
            self.user_status_lbl.config(text=line.upper(), fg=PRIMARY)
        elif "Continuando hacia Estacion 1" in line or "LLEGADO A ESTACION 1" in line:
            self.highlight_step("STEP_1")
            self.user_status_lbl.config(text=line.upper(), fg=PRIMARY)
        elif "Regresando a Estacion 5" in line or "Buscando inicio" in line or "Moviendo primero" in line:
            self.pedido_en_curso = True
            self.highlight_step("STEP_RET")
            self.user_status_lbl.config(text=line.upper(), fg=PRIMARY)
        elif line.startswith("Manual:"):
            self.pedido_en_curso = True
            self.highlight_step(None)
            self.user_status_lbl.config(text=line.upper(), fg=PRIMARY)
        elif "CICLO COMPLETADO" in line or "FINALIZADO" in line:
            self.pedido_en_curso = False
            self.highlight_step(None)
            self.user_pump_badge.config(text="[AGUA] BASE AGUA: LISTA", bg=NEON_SOFT, fg=PRIMARY_DARK)
            self.user_status_lbl.config(text=f"BATIDO LISTO — {line.upper()}", fg=SUCCESS)
        elif line.startswith("LISTO:"):
            self.pedido_en_curso = False
            self.highlight_step(None)
            self.user_pump_badge.config(text="[AGUA] BASE AGUA: LISTA", bg=NEON_SOFT, fg=PRIMARY_DARK)
            self.user_status_lbl.config(text="MÁQUINA LISTA" if "Sistema listo" in line else line.upper(), fg=SUCCESS)
        elif "ERROR:" in line:
            self.pedido_en_curso = False
            self.highlight_step(None)
            self.user_pump_badge.config(text="[AGUA] BASE AGUA: LISTA", bg=NEON_SOFT, fg=PRIMARY_DARK)
            self.user_status_lbl.config(text=f"ERROR: {line}", fg=DANGER)
        elif "detenido" in line:
            self.pedido_en_curso = False
            self.highlight_step(None)
            self.user_pump_badge.config(text="[AGUA] BOMBA DETENIDA", bg="#FEE2E2", fg=DANGER)
            self.user_status_lbl.config(text="[STOP] SISTEMA DETENIDO POR EMERGENCIA", fg=DANGER)

    def write_terminal(self, text):
        if text in ("> DOSIF PING", "> DOSIF STATUS"):
            return
        self.terminal.config(state="normal")
        self.terminal.insert("end", text + "\n")
        self.terminal.see("end")
        if int(self.terminal.index("end-1c").split(".")[0]) > 500:
            self.terminal.delete("1.0", "101.0")
        self.terminal.config(state="disabled")

    # Coordina el cierre de la aplicación y las operaciones activas.
    def on_close(self):
        self.cerrando = True
        self.carro.detener()
        self.conexion.desconectar()
        if self.pago is None:
            self.cerrar_ventana()

    # Libera los recursos de la interfaz y de la conexión.
    def cerrar_ventana(self):
        if self.auto_connect_job is not None:
            self.root.after_cancel(self.auto_connect_job)
            self.auto_connect_job = None
        self.root.after_cancel(self.poll_job)
        self.cancel_speed_job()
        self.root.destroy()


# Crea la ventana Tkinter de referencia con la conexión seleccionada.
def main(*, arduino_virtual=False):
    root = tk.Tk()
    BandaDualApp(root, arduino_virtual=arduino_virtual)
    root.mainloop()
