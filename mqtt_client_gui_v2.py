"""Professional single-file MQTT topic client for Windows.

Requires only Tkinter and paho-mqtt 2.x:
    py -m pip install "paho-mqtt>=2,<3"
"""

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import paho.mqtt.client as mqtt

APP_TITLE = "MQTT Topic Client (Dev. by Nima)"
DEFAULT_HOST = "185.88.154.228"
DEFAULT_PORT = "1883"
DEFAULT_TOPIC = "openwrt/logs"
DEFAULT_LOG_PATH = os.path.join(os.path.expanduser("~"), "mqtt-incoming.log")


def validate_settings(host, port_text, topic):
    host = host.strip()
    if not host:
        raise ValueError("Enter a broker host or IP address.")
    try:
        port = int(port_text.strip())
    except (TypeError, ValueError):
        raise ValueError("Port must be a number from 1 to 65535.")
    if not 1 <= port <= 65535:
        raise ValueError("Port must be a number from 1 to 65535.")
    if not topic:
        raise ValueError("Enter a topic.")
    if "\x00" in topic:
        raise ValueError("Topic cannot contain a NUL character.")
    try:
        encoded_topic = topic.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Topic must be valid UTF-8 text.")
    if len(encoded_topic) > 65535:
        raise ValueError("Topic must be no longer than 65535 UTF-8 bytes.")
    if "+" in topic or "#" in topic:
        raise ValueError("Use one exact topic without '+' or '#'.")
    return host, port, topic


class MqttGui:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("980x720")
        self.root.minsize(700, 520)
        self.root.option_add("*Font", ("Segoe UI", 10))
        self.events = queue.Queue()
        self.client = None
        self.generation = 0
        self.active_generation = None
        self.closing = False
        self.publish_ready = False
        self.current_topic = None
        self.log_file = None
        self.log_path_in_use = None
        self._setup_style()
        self._build_ui()
        self.root.after(100, self._process_events)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _setup_style(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#172333")
        style.configure("Card.TFrame", background="#223247", relief="flat")
        style.configure("TLabel", background="#172333", foreground="#e7edf5")
        style.configure("Card.TLabel", background="#223247", foreground="#e7edf5")
        style.configure("Title.TLabel", background="#172333", foreground="#f4f7fb", font=("Segoe UI", 17, "bold"))
        style.configure("Muted.TLabel", background="#172333", foreground="#aebdce")
        style.configure("Status.TLabel", background="#0f1926", foreground="#8de1b0", padding=(10, 5), font=("Segoe UI", 10, "bold"))
        style.configure("Accent.TButton", background="#168aad", foreground="white", padding=(12, 7))
        style.map("Accent.TButton", background=[("active", "#1da4c7")])
        style.configure("TButton", padding=(10, 6))
        style.configure("TCheckbutton", background="#223247", foreground="#e7edf5")
        style.configure("TPanedwindow", background="#172333")
        style.configure("TSeparator", background="#52677f")

    def _build_ui(self):
        self.root.configure(background="#172333")
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(3, weight=1)
        outer.rowconfigure(4, weight=1)

        ttk.Label(outer, text="MQTT Topic Client (Dev. by Nima :))", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(outer, text="Anonymous MQTT 3.1.1 client  •  QoS 1  •  automatic reconnect", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(2, 14))

        settings = ttk.Frame(outer, style="Card.TFrame", padding=14)
        settings.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        settings.columnconfigure(1, weight=1)
        settings.columnconfigure(3, weight=1)
        ttk.Label(settings, text="Broker host or IP", style="Card.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        self.host_var = tk.StringVar(value=DEFAULT_HOST)
        self.host_entry = ttk.Entry(settings, textvariable=self.host_var)
        self.host_entry.grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Label(settings, text="Port", style="Card.TLabel").grid(row=0, column=2, sticky="w", padx=(18, 8), pady=4)
        self.port_var = tk.StringVar(value=DEFAULT_PORT)
        self.port_entry = ttk.Entry(settings, textvariable=self.port_var, width=9)
        self.port_entry.grid(row=0, column=3, sticky="w", pady=4)
        ttk.Label(settings, text="Exact topic", style="Card.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        self.topic_var = tk.StringVar(value=DEFAULT_TOPIC)
        self.topic_entry = ttk.Entry(settings, textvariable=self.topic_var)
        self.topic_entry.grid(row=1, column=1, columnspan=3, sticky="ew", pady=4)
        controls = ttk.Frame(settings, style="Card.TFrame")
        controls.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(12, 0))
        self.connect_button = ttk.Button(controls, text="Connect", style="Accent.TButton", command=self.connect)
        self.connect_button.pack(side="left")
        self.disconnect_button = ttk.Button(controls, text="Disconnect", command=self.disconnect, state="disabled")
        self.disconnect_button.pack(side="left", padx=7)
        self.status_var = tk.StringVar(value="Disconnected")
        self.status_label = ttk.Label(controls, textvariable=self.status_var, style="Status.TLabel")
        self.status_label.pack(side="left", padx=(10, 0))

        log_card = ttk.Frame(outer, style="Card.TFrame", padding=12)
        log_card.grid(row=3, column=0, sticky="nsew")
        log_card.columnconfigure(0, weight=1)
        log_card.rowconfigure(1, weight=1)
        ttk.Label(log_card, text="Inbound messages", style="Card.TLabel", font=("Segoe UI", 11, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 7))
        # A wide sash makes the vertical resize affordance obvious on Windows.
        self.paned = tk.PanedWindow(log_card, orient="vertical", sashwidth=10, sashrelief="raised", sashpad=1, showhandle=True, cursor="sb_v_double_arrow", bg="#52677f", bd=0, relief="flat")
        self.paned.grid(row=1, column=0, sticky="nsew")
        inbound_pane = tk.Frame(self.paned, bg="#101923")
        inbound_pane.rowconfigure(0, weight=1)
        inbound_pane.columnconfigure(0, weight=1)
        self.log = tk.Text(inbound_pane, wrap="word", state="disabled", bg="#101923", fg="#d8e6f3", insertbackground="white", selectbackground="#245a7a", relief="flat", bd=0, padx=10, pady=8, font=("Consolas", 10))
        scrollbar = ttk.Scrollbar(inbound_pane, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scrollbar.set)
        self.log.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        publish_pane = tk.Frame(self.paned, bg="#223247")
        publish_pane.columnconfigure(0, weight=1)
        publish_pane.rowconfigure(1, weight=1)
        ttk.Label(publish_pane, text="Publish message", style="Card.TLabel").grid(row=0, column=0, sticky="w", padx=10, pady=(8, 4))
        self.publish_box = tk.Text(publish_pane, wrap="word", height=5, bg="#101923", fg="#d8e6f3", insertbackground="white", selectbackground="#245a7a", relief="flat", bd=0, padx=10, pady=8, font=("Consolas", 10))
        self.publish_box.grid(row=1, column=0, sticky="nsew", padx=(10, 5), pady=(0, 10))
        self.publish_button = ttk.Button(publish_pane, text="Publish (QoS 1)", style="Accent.TButton", command=self.publish, state="disabled")
        self.publish_button.grid(row=1, column=1, sticky="ns", padx=(5, 10), pady=(0, 10))
        self.paned.add(inbound_pane, minsize=125, stretch="always")
        self.paned.add(publish_pane, minsize=115, stretch="always")

        logging = ttk.Frame(outer, style="Card.TFrame", padding=12)
        logging.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        logging.columnconfigure(1, weight=1)
        self.save_var = tk.BooleanVar(value=False)
        self.save_check = ttk.Checkbutton(logging, text="Save incoming messages", variable=self.save_var, command=self._toggle_logging)
        self.save_check.grid(row=0, column=0, sticky="w")
        self.log_path_var = tk.StringVar(value=DEFAULT_LOG_PATH)
        self.log_path_entry = ttk.Entry(logging, textvariable=self.log_path_var)
        self.log_path_entry.grid(row=0, column=1, sticky="ew", padx=10)
        self.browse_button = ttk.Button(logging, text="Browse…", command=self._browse_log_path)
        self.browse_button.grid(row=0, column=2)
        self.logging_status_var = tk.StringVar(value="Off — no incoming messages are written")
        ttk.Label(logging, textvariable=self.logging_status_var, style="Muted.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))

        for widget in (self.host_entry, self.port_entry, self.topic_entry, self.publish_box, self.log, self.log_path_entry):
            self._add_context_menu(widget, read_only=(widget is self.log))

    def _add_context_menu(self, widget, read_only=False):
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="Copy", command=lambda: self._event_action(widget, "<<Copy>>"))
        menu.add_command(label="Paste", command=lambda: self._event_action(widget, "<<Paste>>"), state="disabled" if read_only else "normal")
        menu.add_command(label="Cut", command=lambda: self._event_action(widget, "<<Cut>>"), state="disabled" if read_only else "normal")
        menu.add_separator()
        menu.add_command(label="Select All", command=lambda: self._event_action(widget, "<<SelectAll>>"))
        widget._context_menu = menu
        widget.bind("<Button-3>", lambda event, w=widget: self._show_context_menu(event, w), add="+")

    def _show_context_menu(self, event, widget):
        try:
            widget.focus_set()
            widget._context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            widget._context_menu.grab_release()
        return "break"

    def _event_action(self, widget, event_name):
        try:
            widget.focus_set()
            widget.event_generate(event_name)
        except tk.TclError:
            pass

    def _browse_log_path(self):
        path = filedialog.asksaveasfilename(parent=self.root, title="Choose incoming message log", defaultextension=".log", filetypes=[("UTF-8 log", "*.log"), ("All files", "*.*")], initialfile=os.path.basename(self.log_path_var.get()))
        if path:
            self.log_path_var.set(path)
            if self.save_var.get():
                self._restart_logging("Logging file changed; appending to the new file")

    def _toggle_logging(self):
        if self.save_var.get():
            self._restart_logging("Logging enabled; incoming messages append to this UTF-8 file")
        else:
            self._close_log_file()
            self.logging_status_var.set("Off — no incoming messages are written")

    def _close_log_file(self):
        if self.log_file is not None:
            try:
                self.log_file.flush()
                self.log_file.close()
            except OSError:
                pass
        self.log_file = None
        self.log_path_in_use = None

    def _restart_logging(self, message):
        self._close_log_file()
        path = self.log_path_var.get().strip()
        if not path:
            self.save_var.set(False)
            self.logging_status_var.set("Logging disabled: choose a valid file path")
            return
        try:
            parent = os.path.dirname(os.path.abspath(path))
            if not os.path.isdir(parent):
                raise OSError("parent folder does not exist")
            self.log_file = open(path, "a", encoding="utf-8", newline="")
            self.log_path_in_use = path
            self.logging_status_var.set(message + ": " + path)
        except (OSError, ValueError) as exc:
            self.save_var.set(False)
            self.logging_status_var.set("Logging disabled: " + str(exc))
            self._append_log("Incoming-message logging error: " + str(exc))

    def _write_incoming(self, stamp, topic, body, qos, retained):
        if not self.save_var.get():
            return
        if self.log_file is None or self.log_path_in_use != self.log_path_var.get().strip():
            self._restart_logging("Logging file opened; appending to the selected UTF-8 file")
        if self.log_file is None:
            return
        try:
            self.log_file.write(f"[{stamp}] {topic} | QoS {qos} | retained={retained}\n{body}\n\n")
            self.log_file.flush()
        except (OSError, UnicodeError) as exc:
            self._close_log_file()
            self.save_var.set(False)
            self.logging_status_var.set("Logging disabled after write error: " + str(exc))
            self._append_log("Incoming-message logging disabled: " + str(exc))

    def _post(self, generation, kind, *data):
        self.events.put((generation, kind, data))

    def connect(self):
        if self.client is not None:
            return
        try:
            host, port, topic = validate_settings(self.host_var.get(), self.port_var.get(), self.topic_var.get())
        except ValueError as exc:
            messagebox.showerror("Invalid settings", str(exc), parent=self.root)
            return
        self.generation += 1
        generation = self.generation
        self.active_generation = generation
        self.current_topic = topic
        self.publish_ready = False
        self._update_publish()
        self.status_var.set("Connecting")
        self.connect_button.configure(state="disabled")
        self.disconnect_button.configure(state="normal")
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
        self.client = client

        def on_connect(client_obj, userdata, flags, reason_code, properties):
            if reason_code.is_failure:
                self._post(generation, "connect_error", f"Broker rejected connection: {reason_code}")
                return
            self._post(generation, "connected")
            result, mid = client_obj.subscribe(topic, qos=1)
            if result != mqtt.MQTT_ERR_SUCCESS:
                self._post(generation, "subscribe_error", f"Could not send subscription (error {result}).")

        def on_connect_fail(client_obj, userdata):
            self._post(generation, "connect_error", "Connection attempt failed. Check the host, port, and broker.")

        def on_subscribe(client_obj, userdata, mid, reason_code_list, properties):
            if any(code.is_failure for code in reason_code_list):
                self._post(generation, "subscribe_error", "Broker rejected the subscription.")
            else:
                self._post(generation, "subscribed")

        def on_message(client_obj, userdata, message):
            self._post(generation, "message", message.topic, bytes(message.payload), message.qos, message.retain)

        def on_publish(client_obj, userdata, mid, reason_code, properties):
            if reason_code.is_failure:
                self._post(generation, "publish_error", f"Broker rejected publish (message ID {mid}, reason {reason_code}).")
            else:
                self._post(generation, "puback", mid)

        def on_disconnect(client_obj, userdata, disconnect_flags, reason_code, properties):
            if not self.closing:
                self._post(generation, "disconnected", str(reason_code))

        client.on_connect = on_connect
        client.on_connect_fail = on_connect_fail
        client.on_subscribe = on_subscribe
        client.on_message = on_message
        client.on_publish = on_publish
        client.on_disconnect = on_disconnect
        try:
            client.connect_async(host, port, keepalive=60)
            client.loop_start()
        except Exception as exc:
            self._post(generation, "connect_error", f"Could not start connection: {exc}")

    def _cleanup_client(self, client, send_disconnect):
        def worker():
            if send_disconnect:
                try:
                    client.disconnect()
                except Exception:
                    pass
            try:
                client.loop_stop()
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def disconnect(self):
        client = self.client
        if client is None:
            return
        self.client = None
        self.active_generation = None
        self.publish_ready = False
        self._update_publish()
        self.status_var.set("Disconnected")
        self.connect_button.configure(state="normal")
        self.disconnect_button.configure(state="disabled")
        self._cleanup_client(client, True)

    def publish(self):
        client = self.client
        if client is None or not self.publish_ready:
            return
        payload = self.publish_box.get("1.0", "end-1c")
        try:
            info = client.publish(self.current_topic, payload=payload, qos=1, retain=False)
        except Exception as exc:
            self._append_log(f"Publish failed: {exc}")
            return
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            self._append_log(f"Publish could not be queued (error {info.rc}).")
        else:
            self._append_log(f"Publish queued (message ID {info.mid}); waiting for broker PUBACK.")

    def _update_publish(self):
        self.publish_button.configure(state="normal" if self.publish_ready else "disabled")

    def _append_log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _process_events(self):
        if self.closing:
            return
        while True:
            try:
                generation, kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            if generation != self.active_generation:
                continue
            if kind == "connected":
                self.status_var.set("Connected / subscribing")
            elif kind == "subscribed":
                self.status_var.set("Connected / subscribed")
                self.publish_ready = True
                self._update_publish()
            elif kind == "message":
                topic, payload, qos, retained = data
                try:
                    decoded = payload.decode("utf-8")
                    body = "hex: " + payload.hex(" ") if "\x00" in decoded else decoded
                except UnicodeDecodeError:
                    body = "hex: " + payload.hex(" ")
                stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                record = f"[{stamp}] {topic} | QoS {qos} | retained={retained}\n{body}"
                self._append_log(record)
                self._write_incoming(stamp, topic, body, qos, retained)
            elif kind in ("connect_error", "subscribe_error", "publish_error"):
                self.status_var.set("Disconnected" if kind == "connect_error" else "Connected / subscribing")
                self._append_log(data[0])
                if kind == "connect_error":
                    self._retire_client(generation)
            elif kind == "puback":
                self._append_log(f"Broker PUBACK received for message ID {data[0]}.")
            elif kind == "disconnected":
                self.status_var.set("Connection lost; reconnecting")
                self.publish_ready = False
                self._update_publish()
                self._append_log(f"Connection lost (reason {data[0]}). Reconnecting.")
        self.root.after(100, self._process_events)

    def _retire_client(self, generation):
        if self.active_generation != generation:
            return
        client = self.client
        self.client = None
        self.active_generation = None
        self.publish_ready = False
        self._update_publish()
        self.connect_button.configure(state="normal")
        self.disconnect_button.configure(state="disabled")
        if client is not None:
            self._cleanup_client(client, False)

    def close(self):
        self.closing = True
        client = self.client
        self.client = None
        self.active_generation = None
        self._close_log_file()
        if client is not None:
            self._cleanup_client(client, True)
        self.root.destroy()


def main():
    root = tk.Tk()
    MqttGui(root)
    root.mainloop()


if __name__ == "__main__":
    main()
