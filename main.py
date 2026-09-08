import base64
import csv
import json
import threading
import time

from datetime import datetime
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.utils import platform
from kivy.graphics import Color, RoundedRectangle
from kivy.core.window import Window
from kivy.uix.widget import Widget


# ============================================================
# CONFIGURATION
# ============================================================

IS_ANDROID = platform == "android"

# ACR1252U :
# slot 0 = PICC / sans contact
CONTACTLESS_SLOT = 0

# ------------------------------------------------------------
# UID
# ------------------------------------------------------------

# False :
#   UID normal, par exemple :
#   04112D8A1F6680
#
# True :
#   UID inversé :
#   80661F8A2D1104

API_USE_REVERSED_UID = True


# ------------------------------------------------------------
# API CAMIPRO
# ------------------------------------------------------------

API_URL_TEMPLATE = (
    "https://mycamipro2.epfl.ch/api/v2/card/{uid}/user"
)

API_USERNAME = "XXX"

# IMPORTANT :
# remettre le mot de passe localement.
#
# Pour la mise en production définitive, éviter si possible
# de stocker un secret directement dans l'APK.
API_PASSWORD = "XXX"

API_TIMEOUT = 10


# ------------------------------------------------------------
# RFID
# ------------------------------------------------------------

# Empêche plusieurs lectures immédiates du même badge.
CARD_DEBOUNCE_SECONDS = 3.0

# Couper le buzzer automatique du lecteur.
DISABLE_BUZZER = True


# ============================================================
# ANDROID / ACS
# ============================================================

ACTION_USB_PERMISSION = (
    "org.example.rfidtablet.USB_PERMISSION"
)

USB_DEVICE_ATTACHED = (
    "android.hardware.usb.action.USB_DEVICE_ATTACHED"
)

USB_DEVICE_DETACHED = (
    "android.hardware.usb.action.USB_DEVICE_DETACHED"
)


if IS_ANDROID:

    from jnius import (
        autoclass,
        PythonJavaClass,
        java_method,
        cast,
    )

    from android.broadcast import BroadcastReceiver

    # --------------------------------------------------------
    # HTTPS Android natif
    # --------------------------------------------------------

    URL = autoclass(
        "java.net.URL"
    )

    BufferedReader = autoclass(
        "java.io.BufferedReader"
    )

    InputStreamReader = autoclass(
        "java.io.InputStreamReader"
    )

    # --------------------------------------------------------
    # Android
    # --------------------------------------------------------

    PythonActivity = autoclass(
        "org.kivy.android.PythonActivity"
    )

    Context = autoclass(
        "android.content.Context"
    )

    UsbManager = autoclass(
        "android.hardware.usb.UsbManager"
    )

    Intent = autoclass(
        "android.content.Intent"
    )

    PendingIntent = autoclass(
        "android.app.PendingIntent"
    )

    BuildVersion = autoclass(
        "android.os.Build$VERSION"
    )

    # --------------------------------------------------------
    # ACS SDK
    # --------------------------------------------------------

    ACSReader = autoclass(
        "com.acs.smartcard.Reader"
    )


# ============================================================
# LISTENER ACS
# ============================================================

if IS_ANDROID:

    class ACSStateListener(PythonJavaClass):

        __javainterfaces__ = [
            "com/acs/smartcard/Reader$OnStateChangeListener"
        ]

        __javacontext__ = "app"

        def __init__(self, application):

            super().__init__()

            self.application = application

        @java_method("(III)V")
        def onStateChange(
            self,
            slot_num,
            previous_state,
            current_state,
        ):

            self.application.reader_state_changed(
                slot_num,
                previous_state,
                current_state,
            )

class RoundedCard(BoxLayout):

    def __init__(
        self,
        bg_color=(1, 1, 1, 1),
        radius=24,
        **kwargs,
    ):
        super().__init__(**kwargs)

        self.bg_color = bg_color
        self.radius = radius

        with self.canvas.before:

            self.background_color = Color(
                *self.bg_color
            )

            self.background = RoundedRectangle(
                pos=self.pos,
                size=self.size,
                radius=[dp(self.radius)],
            )

        self.bind(
            pos=self.update_background,
            size=self.update_background,
        )

    def update_background(self, *_):

        self.background.pos = self.pos
        self.background.size = self.size

    def set_color(self, color):

        self.background_color.rgba = color


class RoundedButton(Button):

    def __init__(
        self,
        bg_color=(0.75, 0.05, 0.12, 1),
        **kwargs,
    ):
        super().__init__(**kwargs)

        self.background_normal = ""
        self.background_down = ""
        self.background_color = (0, 0, 0, 0)

        self.bg_color = bg_color

        with self.canvas.before:

            self.button_color = Color(
                *self.bg_color
            )

            self.button_background = RoundedRectangle(
                pos=self.pos,
                size=self.size,
                radius=[dp(16)],
            )

        self.bind(
            pos=self.update_background,
            size=self.update_background,
        )

    def update_background(self, *_):

        self.button_background.pos = self.pos
        self.button_background.size = self.size
# ============================================================
# APPLICATION
# ============================================================

class RFIDTabletApp(App):

    title = "RFID Camipro"

    # ========================================================
    # INTERFACE
    # ========================================================

    def build(self):

        # ========================================================
        # VARIABLES
        # ========================================================

        self.reader = None
        self.usb_manager = None
        self.usb_device = None

        self.reader_open = False

        self.state_listener = None
        self.usb_receiver = None
        self.permission_intent = None

        self.read_lock = threading.Lock()

        self.last_uid = None
        self.last_uid_time = 0

        # ========================================================
        # COULEURS
        # ========================================================

        Window.clearcolor = (
            0.95,
            0.96,
            0.97,
            1,
        )

        COLOR_RED = (
            0.78,
            0.03,
            0.10,
            1,
        )

        COLOR_DARK = (
            0.10,
            0.11,
            0.14,
            1,
        )

        COLOR_GRAY = (
            0.42,
            0.44,
            0.48,
            1,
        )

        # ========================================================
        # ROOT
        # ========================================================

        root = BoxLayout(
            orientation="vertical",
            spacing=0,
        )

        # ========================================================
        # HEADER
        # ========================================================

        header = RoundedCard(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(100),
            padding=[
                dp(32),
                dp(18),
            ],
            bg_color=COLOR_RED,
            radius=0,
        )

        header_title = Label(
            text="[b]RFID Camipro[/b]",
            markup=True,
            font_size="30sp",
            color=(1, 1, 1, 1),
            halign="left",
            valign="middle",
        )

        header_title.bind(
            size=lambda instance, value:
            setattr(
                instance,
                "text_size",
                value,
            )
        )

        header.add_widget(
            header_title
        )

        root.add_widget(
            header
        )

        # ========================================================
        # CONTENU
        # ========================================================

        content = BoxLayout(
            orientation="vertical",
            padding=[
                dp(40),
                dp(28),
            ],
            spacing=dp(20),
        )

        # ========================================================
        # CARTE PRINCIPALE
        # ========================================================

        self.main_card = RoundedCard(
            orientation="vertical",
            padding=dp(30),
            spacing=dp(12),
            bg_color=(
                1,
                1,
                1,
                1,
            ),
            radius=28,
        )

        # --------------------------------------------------------
        # Icône / état
        # --------------------------------------------------------

        self.status_icon_label = Label(
            text="◉",
            font_size="64sp",
            color=COLOR_RED,
            size_hint_y=None,
            height=dp(90),
        )

        self.main_card.add_widget(
            self.status_icon_label
        )

        # --------------------------------------------------------
        # Message principal
        # --------------------------------------------------------

        self.card_status_label = Label(
            text="[b]Présentez votre carte[/b]",
            markup=True,
            font_size="32sp",
            color=COLOR_DARK,
            size_hint_y=None,
            height=dp(60),
        )

        self.main_card.add_widget(
            self.card_status_label
        )

        # --------------------------------------------------------
        # Personne
        # --------------------------------------------------------

        self.person_label = Label(
            text="",
            markup=True,
            font_size="36sp",
            color=COLOR_DARK,
            halign="center",
            valign="middle",
            size_hint_y=None,
            height=dp(110),
        )

        self.person_label.bind(
            size=lambda instance, value:
            setattr(
                instance,
                "text_size",
                value,
            )
        )

        self.main_card.add_widget(
            self.person_label
        )

        # --------------------------------------------------------
        # Ligne séparation
        # --------------------------------------------------------

        separator = Widget(
            size_hint_y=None,
            height=dp(1),
        )

        with separator.canvas:
            Color(
                0.88,
                0.89,
                0.91,
                1,
            )

            separator.line = RoundedRectangle(
                pos=separator.pos,
                size=separator.size,
                radius=[1],
            )

        def update_separator(
                instance,
                *_,
        ):
            instance.line.pos = instance.pos
            instance.line.size = instance.size

        separator.bind(
            pos=update_separator,
            size=update_separator,
        )

        self.main_card.add_widget(
            separator
        )

        # --------------------------------------------------------
        # UID
        # --------------------------------------------------------

        self.uid_label = Label(
            text="UID : --",
            font_size="14sp",
            color=COLOR_GRAY,
            size_hint_y=None,
            height=dp(30),
        )

        self.uid_reverse_label = Label(
            text="UID inversé : --",
            font_size="13sp",
            color=COLOR_GRAY,
            size_hint_y=None,
            height=dp(28),
        )

        self.main_card.add_widget(
            self.uid_label
        )

        self.main_card.add_widget(
            self.uid_reverse_label
        )

        content.add_widget(
            self.main_card
        )

        # ========================================================
        # STATUT TECHNIQUE
        # ========================================================

        status_card = RoundedCard(
            orientation="vertical",
            size_hint_y=None,
            height=dp(110),
            padding=[
                dp(22),
                dp(12),
            ],
            spacing=dp(4),
            bg_color=(
                0.90,
                0.91,
                0.93,
                1,
            ),
            radius=18,
        )

        self.reader_label = Label(
            text="Lecteur : recherche...",
            font_size="15sp",
            color=COLOR_DARK,
            halign="left",
            valign="middle",
        )

        self.reader_label.bind(
            size=lambda instance, value:
            setattr(
                instance,
                "text_size",
                value,
            )
        )

        self.api_label = Label(
            text="API : en attente",
            font_size="15sp",
            color=COLOR_DARK,
            halign="left",
            valign="middle",
        )

        self.api_label.bind(
            size=lambda instance, value:
            setattr(
                instance,
                "text_size",
                value,
            )
        )

        status_card.add_widget(
            self.reader_label
        )

        status_card.add_widget(
            self.api_label
        )

        content.add_widget(
            status_card
        )

        # ========================================================
        # BOUTONS
        # ========================================================

        buttons = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(62),
            spacing=dp(15),
        )

        reconnect_button = RoundedButton(
            text="Reconnecter le lecteur",
            font_size="16sp",
            bg_color=COLOR_RED,
        )

        reconnect_button.bind(
            on_release=self.connect_reader
        )

        clear_button = RoundedButton(
            text="Effacer",
            font_size="16sp",
            bg_color=(
                0.30,
                0.32,
                0.35,
                1,
            ),
        )

        clear_button.bind(
            on_release=self.clear_display
        )

        buttons.add_widget(
            reconnect_button
        )

        buttons.add_widget(
            clear_button
        )

        content.add_widget(
            buttons
        )

        # ========================================================
        # LOGS
        # ========================================================

        self.log_output = TextInput(
            text="",
            readonly=True,
            multiline=True,

            # On le conserve pour ton code,
            # mais on ne l'affiche plus.
            size_hint=(
                None,
                None,
            ),

            size=(
                0,
                0,
            ),

            opacity=0,
        )

        content.add_widget(
            self.log_output
        )

        root.add_widget(
            content
        )

        return root

    def set_card_status(
            self,
            message,
    ):

        self.card_status_label.text = (
            f"[b]{message}[/b]"
        )

        # ---------------------------------------------
        # Succès
        # ---------------------------------------------

        if message == "Badge enregistré":

            self.status_icon_label.text = "✓"

            self.status_icon_label.color = (
                0.10,
                0.65,
                0.32,
                1,
            )

        # ---------------------------------------------
        # Carte détectée
        # ---------------------------------------------

        elif message == "Carte détectée":

            self.status_icon_label.text = "●"

            self.status_icon_label.color = (
                0.95,
                0.60,
                0.05,
                1,
            )

        # ---------------------------------------------
        # Erreur
        # ---------------------------------------------

        elif (
                "Erreur" in message
                or
                "non reconnu" in message
        ):

            self.status_icon_label.text = "✕"

            self.status_icon_label.color = (
                0.85,
                0.12,
                0.15,
                1,
            )

        # ---------------------------------------------
        # Attente
        # ---------------------------------------------

        else:

            self.status_icon_label.text = "◉"

            self.status_icon_label.color = (
                0.78,
                0.03,
                0.10,
                1,
            )
    # ========================================================
    # DÉMARRAGE
    # ========================================================

    def on_start(self):

        self.log(
            "Application démarrée"
        )

        if not IS_ANDROID:

            self.set_reader_status(
                "mode PC / PyCharm"
            )

            self.log(
                "Le lecteur ACS est utilisé uniquement "
                "dans l'APK Android."
            )

            return

        try:

            self.init_android()

            Clock.schedule_once(
                lambda dt: self.connect_reader(),
                0.5,
            )

        except Exception as exc:

            self.set_reader_status(
                "Erreur Android"
            )

            self.log(
                f"Erreur initialisation : {exc}"
            )

    # ========================================================
    # INITIALISATION ANDROID
    # ========================================================

    def init_android(self):

        self.activity = (
            PythonActivity.mActivity
        )

        self.usb_manager = (
            self.activity.getSystemService(
                Context.USB_SERVICE
            )
        )

        # ----------------------------------------------------
        # ACS Reader
        # ----------------------------------------------------

        self.reader = ACSReader(
            self.usb_manager
        )

        # ----------------------------------------------------
        # Listener état carte
        # ----------------------------------------------------

        self.state_listener = ACSStateListener(
            self
        )

        self.reader.setOnStateChangeListener(
            self.state_listener
        )

        # ----------------------------------------------------
        # USB BroadcastReceiver
        # ----------------------------------------------------

        self.usb_receiver = BroadcastReceiver(
            self.on_usb_broadcast,
            actions=[
                ACTION_USB_PERMISSION,
                USB_DEVICE_ATTACHED,
                USB_DEVICE_DETACHED,
            ],
        )

        self.usb_receiver.start()

        self.log(
            "USB Android initialisé"
        )

    # ========================================================
    # RECHERCHE DU LECTEUR
    # ========================================================

    def connect_reader(
        self,
        *_,
    ):

        if not IS_ANDROID:

            self.log(
                "Connexion ACS disponible uniquement "
                "sous Android."
            )

            return

        try:

            self.set_reader_status(
                "recherche ACR1252U..."
            )

            device_map = (
                self.usb_manager.getDeviceList()
            )

            devices = (
                device_map.values().toArray()
            )

            self.log(
                f"{len(devices)} périphérique(s) "
                f"USB détecté(s)"
            )

            supported_device = None

            # ------------------------------------------------
            # Cherche un lecteur reconnu par le SDK ACS
            # ------------------------------------------------

            for device in devices:

                vendor_id = (
                    device.getVendorId()
                )

                product_id = (
                    device.getProductId()
                )

                self.log(
                    f"USB VID={vendor_id:04X} "
                    f"PID={product_id:04X}"
                )

                try:

                    if self.reader.isSupported(
                        device
                    ):

                        supported_device = device

                        self.log(
                            "Lecteur ACS compatible trouvé"
                        )

                        break

                except Exception as exc:

                    self.log(
                        f"Erreur test périphérique : {exc}"
                    )

            # ------------------------------------------------
            # Aucun lecteur
            # ------------------------------------------------

            if supported_device is None:

                self.usb_device = None

                self.set_reader_status(
                    "aucun lecteur ACS"
                )

                return

            self.usb_device = supported_device

            # ------------------------------------------------
            # Permission USB
            # ------------------------------------------------

            if self.usb_manager.hasPermission(
                supported_device
            ):

                self.log(
                    "Permission USB déjà accordée"
                )

                self.open_reader(
                    supported_device
                )

            else:

                self.log(
                    "Demande de permission USB"
                )

                self.request_usb_permission(
                    supported_device
                )

        except Exception as exc:

            self.set_reader_status(
                "Erreur USB"
            )

            self.log(
                f"Erreur recherche lecteur : {exc}"
            )

    # ========================================================
    # PERMISSION USB
    # ========================================================

    def request_usb_permission(
        self,
        device,
    ):

        intent = Intent(
            ACTION_USB_PERMISSION
        )

        flags = (
            PendingIntent.FLAG_UPDATE_CURRENT
        )

        # Android 12+
        if BuildVersion.SDK_INT >= 31:

            flags |= (
                PendingIntent.FLAG_MUTABLE
            )

        self.permission_intent = (
            PendingIntent.getBroadcast(
                self.activity,
                0,
                intent,
                flags,
            )
        )

        self.usb_manager.requestPermission(
            device,
            self.permission_intent,
        )

    # ========================================================
    # BROADCAST USB
    # ========================================================

    def on_usb_broadcast(
        self,
        context,
        intent,
    ):

        try:

            action = (
                intent.getAction()
            )

            self.log_threadsafe(
                f"USB : {action}"
            )

            # ------------------------------------------------
            # Permission USB
            # ------------------------------------------------

            if action == ACTION_USB_PERMISSION:

                granted = (
                    intent.getBooleanExtra(
                        UsbManager.EXTRA_PERMISSION_GRANTED,
                        False,
                    )
                )

                if granted:

                    self.log_threadsafe(
                        "Permission USB accordée"
                    )

                    # Important :
                    # ne pas passer le Parcelable reçu
                    # directement à reader.open().
                    #
                    # On rescane pour récupérer un vrai
                    # android.hardware.usb.UsbDevice.
                    Clock.schedule_once(
                        lambda dt:
                        self.connect_reader(),
                        0.3,
                    )

                else:

                    self.set_reader_status_threadsafe(
                        "Permission USB refusée"
                    )

                return

            # ------------------------------------------------
            # USB connecté
            # ------------------------------------------------

            if action == USB_DEVICE_ATTACHED:

                self.log_threadsafe(
                    "USB connecté"
                )

                Clock.schedule_once(
                    lambda dt:
                    self.connect_reader(),
                    0.5,
                )

                return

            # ------------------------------------------------
            # USB déconnecté
            # ------------------------------------------------

            if action == USB_DEVICE_DETACHED:

                self.log_threadsafe(
                    "Périphérique USB déconnecté"
                )

                self.close_reader()

                return

        except Exception as exc:

            self.log_threadsafe(
                f"Erreur USB broadcast : {exc}"
            )

    # ========================================================
    # OUVERTURE DU LECTEUR
    # ========================================================

    def open_reader(
        self,
        device,
    ):

        try:

            # ------------------------------------------------
            # Ferme une ancienne connexion éventuelle
            # ------------------------------------------------

            if self.reader_open:

                try:

                    self.reader.close()

                except Exception:

                    pass

                self.reader_open = False

            self.log_threadsafe(
                "Ouverture du lecteur ACS..."
            )

            # ------------------------------------------------
            # IMPORTANT :
            # une seule ouverture
            # ------------------------------------------------

            self.reader.open(
                device
            )

            self.usb_device = device
            self.reader_open = True

            # ------------------------------------------------
            # Infos lecteur
            # ------------------------------------------------

            try:

                reader_name = (
                    self.reader.getReaderName()
                )

            except Exception:

                reader_name = (
                    "ACS ACR1252U"
                )

            try:

                slot_count = (
                    self.reader.getNumSlots()
                )

            except Exception:

                slot_count = "?"

            self.set_reader_status_threadsafe(
                f"{reader_name} connecté"
            )

            self.log_threadsafe(
                f"Lecteur prêt - slots : {slot_count}"
            )

            # ------------------------------------------------
            # Buzzer
            # ------------------------------------------------

            if DISABLE_BUZZER:

                self.disable_reader_buzzer()

            # ------------------------------------------------
            # Prêt
            # ------------------------------------------------

            self.set_card_status_threadsafe(
                "Présentez votre carte"
            )

        except Exception as exc:

            self.reader_open = False

            self.set_reader_status_threadsafe(
                "Erreur ouverture"
            )

            self.log_threadsafe(
                f"Erreur open ACS : {exc}"
            )

    # ========================================================
    # BUZZER
    # ========================================================

    def disable_reader_buzzer(self):

        try:

            self.log_threadsafe(
                "Désactivation du buzzer..."
            )

            # ------------------------------------------------
            # ACR1252U
            #
            # E0 00 00 21 01 47
            #
            # 0x47 :
            # désactive les bips automatiques tout en
            # conservant les indications LED.
            # ------------------------------------------------

            command = [
                0xE0,
                0x00,
                0x00,
                0x21,
                0x01,
                0x47,
            ]

            response = [
                0
            ] * 64

            response_length = (
                self.reader.control(
                    CONTACTLESS_SLOT,
                    ACSReader.IOCTL_CCID_ESCAPE,
                    command,
                    len(command),
                    response,
                    len(response),
                )
            )

            result = [
                response[i] & 0xFF
                for i in range(
                    response_length
                )
            ]

            self.log_threadsafe(
                "Réponse buzzer : "
                + " ".join(
                    f"{value:02X}"
                    for value in result
                )
            )

            self.log_threadsafe(
                "Buzzer désactivé"
            )

        except Exception as exc:

            # Une erreur buzzer ne doit pas empêcher
            # le lecteur RFID de fonctionner.
            self.log_threadsafe(
                f"Buzzer non modifié : {exc}"
            )

    # ========================================================
    # CHANGEMENT ÉTAT CARTE
    # ========================================================

    def reader_state_changed(
        self,
        slot_num,
        previous_state,
        current_state,
    ):

        try:

            self.log_threadsafe(
                f"Carte slot {slot_num}: "
                f"{previous_state} -> {current_state}"
            )

            # ------------------------------------------------
            # ACR1252U :
            # seul le slot PICC nous intéresse.
            # ------------------------------------------------

            if slot_num != CONTACTLESS_SLOT:

                self.log_threadsafe(
                    f"Slot {slot_num} ignoré"
                )

                return

            # ------------------------------------------------
            # Carte présente
            # ------------------------------------------------

            if (
                current_state
                ==
                ACSReader.CARD_PRESENT
            ):

                self.set_card_status_threadsafe(
                    "Carte détectée"
                )

                self.read_uid(
                    slot_num
                )

                return

            # ------------------------------------------------
            # Carte retirée
            # ------------------------------------------------

            if (
                current_state
                ==
                ACSReader.CARD_ABSENT
            ):

                self.set_card_status_threadsafe(
                    "Présentez votre carte"
                )

                return

        except Exception as exc:

            self.log_threadsafe(
                f"Erreur état carte : {exc}"
            )

    # ========================================================
    # LECTURE UID
    # ========================================================

    def read_uid(
        self,
        slot_num,
    ):

        # Empêche deux lectures simultanées.
        if not self.read_lock.acquire(
            blocking=False
        ):

            return

        try:

            self.log_threadsafe(
                "Lecture UID..."
            )

            # ------------------------------------------------
            # Initialisation carte
            # ------------------------------------------------

            self.reader.power(
                slot_num,
                ACSReader.CARD_WARM_RESET,
            )

            self.reader.setProtocol(
                slot_num,
                ACSReader.PROTOCOL_T0
                |
                ACSReader.PROTOCOL_T1,
            )

            # ------------------------------------------------
            # GET UID
            #
            # FF CA 00 00 00
            # ------------------------------------------------

            command = [
                0xFF,
                0xCA,
                0x00,
                0x00,
                0x00,
            ]

            response = [
                0
            ] * 300

            response_length = (
                self.reader.transmit(
                    slot_num,
                    command,
                    len(command),
                    response,
                    len(response),
                )
            )

            if response_length < 2:

                raise RuntimeError(
                    "Réponse UID trop courte"
                )

            # ------------------------------------------------
            # Conversion bytes Java -> Python
            # ------------------------------------------------

            result = [
                response[i] & 0xFF
                for i in range(
                    response_length
                )
            ]

            self.log_threadsafe(
                "APDU : "
                + " ".join(
                    f"{value:02X}"
                    for value in result
                )
            )

            # ------------------------------------------------
            # Status word
            # ------------------------------------------------

            sw1 = result[-2]
            sw2 = result[-1]

            if (
                sw1 != 0x90
                or
                sw2 != 0x00
            ):

                raise RuntimeError(
                    f"Erreur APDU "
                    f"{sw1:02X} {sw2:02X}"
                )

            # ------------------------------------------------
            # UID
            # ------------------------------------------------

            uid_bytes = (
                result[:-2]
            )

            uid = "".join(
                f"{value:02X}"
                for value in uid_bytes
            )

            reversed_uid = "".join(
                f"{value:02X}"
                for value
                in reversed(uid_bytes)
            )

            # ------------------------------------------------
            # Anti double lecture
            # ------------------------------------------------

            now = time.monotonic()

            if (
                uid == self.last_uid
                and
                (
                    now
                    -
                    self.last_uid_time
                )
                <
                CARD_DEBOUNCE_SECONDS
            ):

                self.log_threadsafe(
                    "Double lecture ignorée"
                )

                return

            self.last_uid = uid
            self.last_uid_time = now

            # ------------------------------------------------
            # Affichage
            # ------------------------------------------------

            self.show_uid_threadsafe(
                uid,
                reversed_uid,
            )

            # ------------------------------------------------
            # UID API
            # ------------------------------------------------

            if API_USE_REVERSED_UID:

                api_uid = reversed_uid

            else:

                api_uid = uid

            # ------------------------------------------------
            # API
            # ------------------------------------------------

            if API_URL_TEMPLATE:

                threading.Thread(
                    target=self.call_api,
                    args=(
                        uid,
                        reversed_uid,
                        api_uid,
                    ),
                    daemon=True,
                ).start()

            else:

                self.set_api_status_threadsafe(
                    "API : désactivée"
                )

                self.save_scan(
                    uid=uid,
                    reversed_uid=reversed_uid,
                    api_uid=api_uid,
                    sciper="",
                    firstname="",
                    lastname="",
                    api_status="API désactivée",
                )

        except Exception as exc:

            self.set_card_status_threadsafe(
                "Erreur de lecture"
            )

            self.log_threadsafe(
                f"Erreur UID : {exc}"
            )

        finally:

            self.read_lock.release()

    # ========================================================
    # HTTPS ANDROID NATIF
    # ========================================================

    def android_https_get(
        self,
        url,
        headers=None,
    ):

        if not IS_ANDROID:

            raise RuntimeError(
                "HTTPS Android disponible uniquement "
                "dans l'APK."
            )

        connection = None
        reader = None

        try:

            self.log_threadsafe(
                "Connexion HTTPS Android..."
            )

            java_url = URL(
                url
            )

            connection = cast(
                "javax.net.ssl.HttpsURLConnection",
                java_url.openConnection(),
            )

            connection.setConnectTimeout(
                API_TIMEOUT * 1000
            )

            connection.setReadTimeout(
                API_TIMEOUT * 1000
            )

            connection.setRequestMethod(
                "GET"
            )

            connection.setDoInput(
                True
            )

            connection.setUseCaches(
                False
            )

            # ------------------------------------------------
            # Headers
            # ------------------------------------------------

            if headers:

                for key, value in headers.items():

                    connection.setRequestProperty(
                        key,
                        value,
                    )

            # ------------------------------------------------
            # Connexion
            # ------------------------------------------------

            connection.connect()

            status_code = (
                connection.getResponseCode()
            )

            self.log_threadsafe(
                f"HTTP Android : {status_code}"
            )

            # ------------------------------------------------
            # Flux réponse
            # ------------------------------------------------

            if (
                200
                <=
                status_code
                <
                400
            ):

                stream = (
                    connection.getInputStream()
                )

            else:

                stream = (
                    connection.getErrorStream()
                )

            if stream is None:

                return (
                    status_code,
                    "",
                )

            reader = BufferedReader(
                InputStreamReader(
                    stream,
                    "UTF-8",
                )
            )

            lines = []

            while True:

                line = (
                    reader.readLine()
                )

                if line is None:

                    break

                lines.append(
                    str(line)
                )

            text = "\n".join(
                lines
            )

            return (
                status_code,
                text,
            )

        finally:

            try:

                if reader is not None:

                    reader.close()

            except Exception:

                pass

            try:

                if connection is not None:

                    connection.disconnect()

            except Exception:

                pass

    # ========================================================
    # API CAMIPRO
    # ========================================================

    def call_api(
        self,
        uid,
        reversed_uid,
        api_uid,
    ):

        try:

            self.set_api_status_threadsafe(
                "API : recherche..."
            )

            # ------------------------------------------------
            # URL
            # ------------------------------------------------

            url = (
                API_URL_TEMPLATE.format(
                    uid=api_uid
                )
            )

            self.log_threadsafe(
                f"Appel API UID={api_uid}"
            )

            # ------------------------------------------------
            # Headers
            # ------------------------------------------------

            headers = {
                "Accept": "application/json",
            }

            # ------------------------------------------------
            # Basic Authentication
            # ------------------------------------------------

            if (
                API_USERNAME
                and
                API_PASSWORD
            ):

                credentials = (
                    f"{API_USERNAME}:"
                    f"{API_PASSWORD}"
                )

                encoded = (
                    base64.b64encode(
                        credentials.encode(
                            "utf-8"
                        )
                    )
                    .decode(
                        "ascii"
                    )
                )

                headers[
                    "Authorization"
                ] = (
                    f"Basic {encoded}"
                )

            # ------------------------------------------------
            # HTTPS NATIF ANDROID
            #
            # IMPORTANT :
            # plus aucun urllib / ssl / certifi ici.
            # ------------------------------------------------

            status_code, text = (
                self.android_https_get(
                    url,
                    headers,
                )
            )

            # ------------------------------------------------
            # Erreurs HTTP
            # ------------------------------------------------

            if status_code == 404:

                self.set_api_status_threadsafe(
                    "API : badge inconnu"
                )

                self.set_card_status_threadsafe(
                    "Badge non reconnu"
                )

                self.show_person_threadsafe(
                    "",
                    "Utilisateur non trouvé",
                    "",
                )

                self.save_scan(
                    uid=uid,
                    reversed_uid=reversed_uid,
                    api_uid=api_uid,
                    sciper="",
                    firstname="",
                    lastname="",
                    api_status="HTTP 404",
                )

                return

            if status_code in (
                401,
                403,
            ):

                self.set_api_status_threadsafe(
                    f"API : HTTP {status_code}"
                )

                self.set_card_status_threadsafe(
                    "Erreur authentification API"
                )

                self.log_threadsafe(
                    f"Authentification API refusée "
                    f"({status_code})"
                )

                self.save_scan(
                    uid=uid,
                    reversed_uid=reversed_uid,
                    api_uid=api_uid,
                    sciper="",
                    firstname="",
                    lastname="",
                    api_status=f"HTTP {status_code}",
                )

                return

            if not (
                200
                <=
                status_code
                <
                300
            ):

                self.set_api_status_threadsafe(
                    f"API : HTTP {status_code}"
                )

                self.set_card_status_threadsafe(
                    "Erreur serveur"
                )

                self.log_threadsafe(
                    f"Erreur API HTTP "
                    f"{status_code}: {text}"
                )

                self.save_scan(
                    uid=uid,
                    reversed_uid=reversed_uid,
                    api_uid=api_uid,
                    sciper="",
                    firstname="",
                    lastname="",
                    api_status=f"HTTP {status_code}",
                )

                return

            # ------------------------------------------------
            # JSON
            # ------------------------------------------------

            if not text:

                raise RuntimeError(
                    "Réponse API vide"
                )

            data = json.loads(
                text
            )

            self.log_threadsafe(
                "Réponse API reçue"
            )

            # ------------------------------------------------
            # Récupération SCIPER
            # ------------------------------------------------

            sciper = self.get_first_value(
                data,
                [
                    "sciper",
                    "SCIPER",
                    "sciper_id",
                    "user_id",
                    "id",
                ],
            )

            # ------------------------------------------------
            # Prénom
            # ------------------------------------------------

            firstname = self.get_first_value(
                data,
                [
                    "firstname",
                    "first_name",
                    "firstName",
                    "prenom",
                    "prénom",
                    "given_name",
                ],
            )

            # ------------------------------------------------
            # Nom
            # ------------------------------------------------

            lastname = self.get_first_value(
                data,
                [
                    "lastname",
                    "last_name",
                    "lastName",
                    "name",
                    "nom",
                    "surname",
                    "family_name",
                ],
            )

            # ------------------------------------------------
            # API imbriquée sous "user"
            # ------------------------------------------------

            if (
                isinstance(
                    data,
                    dict,
                )
                and
                isinstance(
                    data.get("user"),
                    dict,
                )
            ):

                user_data = (
                    data["user"]
                )

                if not sciper:

                    sciper = (
                        self.get_first_value(
                            user_data,
                            [
                                "sciper",
                                "SCIPER",
                                "id",
                            ],
                        )
                    )

                if not firstname:

                    firstname = (
                        self.get_first_value(
                            user_data,
                            [
                                "firstname",
                                "first_name",
                                "firstName",
                                "prenom",
                                "prénom",
                                "given_name",
                            ],
                        )
                    )

                if not lastname:

                    lastname = (
                        self.get_first_value(
                            user_data,
                            [
                                "lastname",
                                "last_name",
                                "lastName",
                                "name",
                                "nom",
                                "surname",
                                "family_name",
                            ],
                        )
                    )

            # ------------------------------------------------
            # Conversion texte
            # ------------------------------------------------

            sciper = (
                str(sciper)
                if sciper is not None
                else ""
            )

            firstname = (
                str(firstname)
                if firstname is not None
                else ""
            )

            lastname = (
                str(lastname)
                if lastname is not None
                else ""
            )

            # ------------------------------------------------
            # Affichage
            # ------------------------------------------------

            if (
                firstname
                or
                lastname
            ):

                self.show_person_threadsafe(
                    firstname,
                    lastname,
                    sciper,
                )

                self.set_api_status_threadsafe(
                    "API : personne trouvée"
                )

                self.set_card_status_threadsafe(
                    "Badge enregistré"
                )

                self.log_threadsafe(
                    f"Personne : "
                    f"{firstname} {lastname} "
                    f"({sciper})"
                )

            else:

                self.show_person_threadsafe(
                    "",
                    "Utilisateur inconnu",
                    sciper,
                )

                self.set_api_status_threadsafe(
                    "API : données utilisateur incomplètes"
                )

                self.set_card_status_threadsafe(
                    "Badge enregistré"
                )

            # ------------------------------------------------
            # CSV
            # ------------------------------------------------

            self.save_scan(
                uid=uid,
                reversed_uid=reversed_uid,
                api_uid=api_uid,
                sciper=sciper,
                firstname=firstname,
                lastname=lastname,
                api_status="OK",
            )

        except json.JSONDecodeError as exc:

            self.set_api_status_threadsafe(
                "API : JSON invalide"
            )

            self.set_card_status_threadsafe(
                "Erreur API"
            )

            self.log_threadsafe(
                f"JSON API invalide : {exc}"
            )

            self.save_scan(
                uid=uid,
                reversed_uid=reversed_uid,
                api_uid=api_uid,
                sciper="",
                firstname="",
                lastname="",
                api_status="JSON invalide",
            )

        except Exception as exc:

            self.set_api_status_threadsafe(
                "API : erreur"
            )

            self.set_card_status_threadsafe(
                "Erreur API"
            )

            self.log_threadsafe(
                f"Erreur API : {exc}"
            )

            self.save_scan(
                uid=uid,
                reversed_uid=reversed_uid,
                api_uid=api_uid,
                sciper="",
                firstname="",
                lastname="",
                api_status=str(exc),
            )

    # ========================================================
    # UTILITAIRE JSON
    # ========================================================

    @staticmethod
    def get_first_value(
        data,
        possible_keys,
    ):

        if not isinstance(
            data,
            dict,
        ):

            return ""

        for key in possible_keys:

            value = (
                data.get(key)
            )

            if (
                value is not None
                and
                value != ""
            ):

                return value

        return ""

    # ========================================================
    # CSV
    # ========================================================

    def save_scan(
        self,
        uid,
        reversed_uid,
        api_uid,
        sciper="",
        firstname="",
        lastname="",
        api_status="",
    ):

        try:

            output_dir = Path(
                self.user_data_dir
            )

            output_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            csv_path = (
                output_dir
                /
                "rfid_passages.csv"
            )

            file_exists = (
                csv_path.exists()
            )

            now = datetime.now()

            with csv_path.open(
                "a",
                newline="",
                encoding="utf-8",
            ) as csv_file:

                writer = csv.writer(
                    csv_file
                )

                if not file_exists:

                    writer.writerow(
                        [
                            "timestamp",
                            "date",
                            "heure",
                            "uid",
                            "uid_reversed",
                            "uid_api",
                            "sciper",
                            "firstname",
                            "lastname",
                            "api_status",
                        ]
                    )

                writer.writerow(
                    [
                        now.isoformat(
                            timespec="seconds"
                        ),
                        now.strftime(
                            "%d.%m.%Y"
                        ),
                        now.strftime(
                            "%H:%M:%S"
                        ),
                        uid,
                        reversed_uid,
                        api_uid,
                        sciper,
                        firstname,
                        lastname,
                        api_status,
                    ]
                )

            person = (
                f"{firstname} {lastname}"
            ).strip()

            if person:

                self.log_threadsafe(
                    f"Passage CSV : "
                    f"{person} ({sciper})"
                )

            else:

                self.log_threadsafe(
                    f"Passage CSV : UID {api_uid}"
                )

            self.log_threadsafe(
                f"CSV : {csv_path}"
            )

        except Exception as exc:

            self.log_threadsafe(
                f"Erreur CSV : {exc}"
            )

    # ========================================================
    # AFFICHAGE UID
    # ========================================================

    def show_uid_threadsafe(
        self,
        uid,
        reversed_uid,
    ):

        Clock.schedule_once(
            lambda dt:
            self.show_uid(
                uid,
                reversed_uid,
            ),
            0,
        )

    def show_uid(
        self,
        uid,
        reversed_uid,
    ):

        self.uid_label.text = (
            f"UID : {uid}"
        )

        self.uid_reverse_label.text = (
            f"UID inversé : {reversed_uid}"
        )

    # ========================================================
    # AFFICHAGE PERSONNE
    # ========================================================

    def show_person_threadsafe(
        self,
        firstname,
        lastname,
        sciper,
    ):

        Clock.schedule_once(
            lambda dt:
            self.show_person(
                firstname,
                lastname,
                sciper,
            ),
            0,
        )

    def show_person(
            self,
            firstname,
            lastname,
            sciper,
    ):

        full_name = (
            f"{firstname} {lastname}"
        ).strip()

        if not full_name:
            self.person_label.text = ""

            return

        if sciper:

            self.person_label.text = (
                f"[b]{full_name}[/b]\n"
                f"[size=20sp][color=#777777]"
                f"SCIPER {sciper}"
                f"[/color][/size]"
            )

        else:

            self.person_label.text = (
                f"[b]{full_name}[/b]"
            )
    # ========================================================
    # EFFACER
    # ========================================================

    def clear_display(
        self,
        *_,
    ):

        self.card_status_label.text = (
            "Présentez votre carte"
        )

        self.person_label.text = ""

        self.uid_label.text = (
            "UID : --"
        )

        self.uid_reverse_label.text = (
            "UID inversé : --"
        )

        self.api_label.text = (
            "API : --"
        )

        self.log_output.text = ""

        self.last_uid = None
        self.last_uid_time = 0

    # ========================================================
    # STATUS LECTEUR
    # ========================================================

    def set_reader_status(
        self,
        message,
    ):

        self.reader_label.text = (
            f"Lecteur : {message}"
        )

    def set_reader_status_threadsafe(
        self,
        message,
    ):

        Clock.schedule_once(
            lambda dt:
            self.set_reader_status(
                message
            ),
            0,
        )

    # ========================================================
    # STATUS CARTE
    # ========================================================

    def set_card_status(
        self,
        message,
    ):

        self.card_status_label.text = (
            message
        )

    def set_card_status_threadsafe(
        self,
        message,
    ):

        Clock.schedule_once(
            lambda dt:
            self.set_card_status(
                message
            ),
            0,
        )

    # ========================================================
    # STATUS API
    # ========================================================

    def set_api_status(
        self,
        message,
    ):

        self.api_label.text = (
            message
        )

    def set_api_status_threadsafe(
        self,
        message,
    ):

        Clock.schedule_once(
            lambda dt:
            self.set_api_status(
                message
            ),
            0,
        )

    # ========================================================
    # LOG
    # ========================================================

    def log(
        self,
        message,
    ):

        timestamp = (
            datetime.now().strftime(
                "%H:%M:%S"
            )
        )

        line = (
            f"[{timestamp}] "
            f"{message}"
        )

        print(
            line
        )

        if hasattr(
            self,
            "log_output",
        ):

            self.log_output.text += (
                line
                +
                "\n"
            )

    def log_threadsafe(
        self,
        message,
    ):

        Clock.schedule_once(
            lambda dt:
            self.log(
                message
            ),
            0,
        )

    # ========================================================
    # FERMETURE LECTEUR
    # ========================================================

    def close_reader(self):

        try:

            if self.reader is not None:

                self.reader.close()

        except Exception as exc:

            self.log_threadsafe(
                f"Erreur fermeture : {exc}"
            )

        self.reader_open = False
        self.usb_device = None

        self.set_reader_status_threadsafe(
            "déconnecté"
        )

    # ========================================================
    # APPLICATION LIFECYCLE
    # ========================================================

    def on_pause(self):

        return True

    def on_stop(self):

        if not IS_ANDROID:

            return

        try:

            self.close_reader()

        except Exception:

            pass

        try:

            if self.usb_receiver:

                self.usb_receiver.stop()

        except Exception:

            pass


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    RFIDTabletApp().run()