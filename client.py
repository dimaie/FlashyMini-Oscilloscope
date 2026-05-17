import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import sys
import serial
import serial.tools.list_ports
import threading
import numpy as np
import time
import json
import os

from oscilloscope_display import OscilloscopeDisplay

class FlashyMiniClient:
    def __init__(self, root):
        self.root = root
        self.root.title("FlashyMini Oscilloscope Client")
        self.root.resizable(False, False)
        self.serial_port = None
        self.is_running = False
        self.capture_size = 1024
        
        self.load_calibration()
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        self.setup_ui()
        
        # Defer port population so the UI can render first
        self.root.after(100, self.populate_ports)
        self.root.after(100, self.on_timebase_change)

    def load_calibration(self):
        self.calibration = {
            "Voltage (1x)": {"adc_offset": 62, "adc_voltage_range": 1.33, "adc_steps": 167.0},
            "Voltage (10x)": {"adc_offset": 62, "adc_voltage_range": 13.3, "adc_steps": 167.0}
        }
        
        calib_file = "calibration.json"
        if os.path.exists(calib_file):
            try:
                with open(calib_file, 'r') as f:
                    data = json.load(f)
                    if "Voltage (1x)" in data: self.calibration["Voltage (1x)"].update(data["Voltage (1x)"])
                    if "Voltage (10x)" in data: self.calibration["Voltage (10x)"].update(data["Voltage (10x)"])
            except Exception as e:
                print(f"Failed to load calibration: {e}")
        else:
            try:
                with open(calib_file, 'w') as f:
                    json.dump(self.calibration, f, indent=4)
            except:
                pass

    def setup_ui(self):
        # Header/Controls Frame
        control_frame = ttk.Frame(self.root, padding="10")
        control_frame.pack(side=tk.TOP, fill=tk.X)
        
        ttk.Label(control_frame, text="COM Port:").pack(side=tk.LEFT, padx=(0, 5))
        
        # Combobox for port selection
        self.port_cb = ttk.Combobox(control_frame, width=20, state="readonly")
        self.port_cb.pack(side=tk.LEFT, padx=5)
        
        self.btn_refresh = ttk.Button(control_frame, text="Refresh Ports", command=self.populate_ports)
        self.btn_refresh.pack(side=tk.LEFT, padx=5)
        
        self.btn_connect = ttk.Button(control_frame, text="Connect", command=self.toggle_connection)
        self.btn_connect.pack(side=tk.LEFT, padx=5)

        # Upload Button
        self.btn_upload = ttk.Button(control_frame, text="Upload RBF", command=self.upload_bitstream, state=tk.DISABLED)
        self.btn_upload.pack(side=tk.LEFT, padx=5)

        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(control_frame, variable=self.progress_var, maximum=100, length=100)
        self.progress_bar.pack(side=tk.LEFT, padx=5)

        # Trigger Controls
        ttk.Separator(control_frame, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=15)
        
        ttk.Label(control_frame, text="Mode:").pack(side=tk.LEFT)
        self.mode_var = tk.StringVar(value="Auto")
        self.combo_mode = ttk.Combobox(control_frame, textvariable=self.mode_var, values=["Auto", "Normal", "Single"], width=8, state=tk.DISABLED)
        self.combo_mode.pack(side=tk.LEFT, padx=5)

        ttk.Label(control_frame, text="Edge:").pack(side=tk.LEFT, padx=(10, 0))
        self.edge_var = tk.StringVar(value="Rising")
        self.combo_edge = ttk.Combobox(control_frame, textvariable=self.edge_var, values=["Rising", "Falling"], width=8, state=tk.DISABLED)
        self.combo_edge.pack(side=tk.LEFT, padx=5)
        
        ttk.Label(control_frame, text="Timebase:").pack(side=tk.LEFT, padx=(10, 0))
        self.timebase_var = tk.StringVar(value="16.7 ns")
        self.combo_timebase = ttk.Combobox(control_frame, textvariable=self.timebase_var, 
                                           values=["16.7 ns", "33.3 ns", "50 ns", "100 ns", "200 ns", "500 ns", 
                                                   "1 us", "2 us", "5 us", "10 us", "20 us", "50 us", "100 us",
                                                   "200 us", "500 us", "1 ms", "2 ms", "5 ms"], 
                                           width=8, state=tk.DISABLED)
        self.combo_timebase.pack(side=tk.LEFT, padx=5)
        self.combo_timebase.bind("<<ComboboxSelected>>", self.on_timebase_change)

        ttk.Label(control_frame, text="Y-Axis:").pack(side=tk.LEFT, padx=(10, 0))
        self.yaxis_var = tk.StringVar(value="ADC")
        self.combo_yaxis = ttk.Combobox(control_frame, textvariable=self.yaxis_var, values=["ADC", "Voltage (1x)", "Voltage (10x)"], width=12, state=tk.DISABLED)
        self.combo_yaxis.pack(side=tk.LEFT, padx=5)
        self.combo_yaxis.bind("<<ComboboxSelected>>", self.on_yaxis_change)

        self.btn_run = ttk.Button(control_frame, text="Run", command=self.toggle_run, state=tk.DISABLED)
        self.btn_run.pack(side=tk.LEFT, padx=(15, 5))
        
        self.lbl_run_state = ttk.Label(control_frame, text="Stopped", foreground="red", font=('Arial', 10, 'bold'), width=10)
        self.lbl_run_state.pack(side=tk.LEFT, padx=5)

        # Plotting Area Frame
        plot_frame = ttk.Frame(self.root)
        plot_frame.pack(side=tk.BOTTOM, fill=tk.BOTH, expand=True)

        self.display = OscilloscopeDisplay(plot_frame, calibration=self.calibration)
        self.display.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    def on_timebase_change(self, event=None):
        timebase_str = self.timebase_var.get()
        tb_map = {
            "16.7 ns": 0, "33.3 ns": 1, "50 ns": 2, "100 ns": 5,
            "200 ns": 11, "500 ns": 29, "1 us": 59, "2 us": 119,
            "5 us": 299, "10 us": 599, "20 us": 1199, "50 us": 2999,
            "100 us": 5999, "200 us": 11999, "500 us": 29999,
            "1 ms": 59999, "2 ms": 119999, "5 ms": 299999
        }
        tb_val = tb_map.get(timebase_str, 0)
        ns_per_sample = (tb_val + 1) * (1000.0 / 60.0)
        total_ns = ns_per_sample * self.capture_size
        
        t2_s = total_ns / 1_000_000_000.0
        
        if total_ns >= 1_000_000_000:
            unit, time_mult = "s", 1.0
        elif total_ns >= 1_000_000:
            unit, time_mult = "ms", 1e3
        elif total_ns >= 1_000:
            unit, time_mult = "us", 1e6
        else:
            unit, time_mult = "ns", 1e9
            
        run_state = self.lbl_run_state.cget("text")
        if not self.is_running or run_state == "Waiting" or len(self.display.x_data) == 0:
            self.display.update_timebase(t2_s, unit, time_mult)

    def on_yaxis_change(self, event=None):
        self.display.set_y_mode(self.yaxis_var.get())

    def on_closing(self):
        self.is_running = False
        self.root.quit()
        self.root.destroy()
        sys.exit(0)

    def populate_ports(self):
        """Finds all available COM ports and populates the drop-down."""
        ports = serial.tools.list_ports.comports()
        port_list = [f"{port.device} - {port.description}" for port in ports]
        self.port_cb['values'] = port_list
        
        if port_list:
            self.port_cb.current(0) # Suggest the first available COM port
        else:
            self.port_cb.set('No ports found')

    def toggle_connection(self):
        if self.serial_port is None or not self.serial_port.is_open:
            selection = self.port_cb.get()
            if not selection or selection == 'No ports found':
                messagebox.showerror("Error", "Please select a valid COM port.")
                return
            
            # Extract just the 'COMx' or '/dev/ttyUSBx' part
            port_name = selection.split(" - ")[0]
            
            try:
                # FlashyMini uses 115200 baud according to the Verilog source
                self.serial_port = serial.Serial(port_name, baudrate=115200, timeout=0.5)
                self.btn_connect.config(text="Disconnect")
                self.btn_run.config(state=tk.NORMAL)
                self.btn_upload.config(state=tk.NORMAL)
                self.port_cb.config(state=tk.DISABLED)
                self.combo_mode.config(state="readonly")
                self.combo_edge.config(state="readonly")
                self.combo_timebase.config(state="readonly")
                self.combo_yaxis.config(state="readonly")
            except Exception as e:
                messagebox.showerror("Connection Error", str(e))
        else:
            self.is_running = False
            self.serial_port.close()
            self.btn_connect.config(text="Connect")
            self.btn_run.config(text="Run", state=tk.DISABLED)
            self.lbl_run_state.config(text="Stopped", foreground="red")
            self.btn_upload.config(state=tk.DISABLED)
            self.port_cb.config(state="readonly")
            self.combo_mode.config(state=tk.DISABLED)
            self.combo_edge.config(state=tk.DISABLED)
            self.combo_timebase.config(state=tk.DISABLED)
            self.combo_yaxis.config(state=tk.DISABLED)

    def toggle_run(self):
        if self.is_running:
            self.is_running = False
            self.btn_run.config(text="Run")
            self.lbl_run_state.config(text="Stopped", foreground="red")
        else:
            self.is_running = True
            self.btn_run.config(text="Stop")
            self.lbl_run_state.config(text="Running", foreground="green")
            threading.Thread(target=self._run_loop, daemon=True).start()

    def _run_loop(self):
        while self.is_running and self.serial_port and self.serial_port.is_open:
            self._acquire_task_sync()
            
    def _acquire_task_sync(self):
        threshold = int(self.display.threshold)
        mode_str = self.mode_var.get()
        auto_trigger = 1 if mode_str == "Auto" else 0
        edge_val = 1 if self.edge_var.get() == "Falling" else 0
        config_byte = edge_val | (auto_trigger << 1)
        
        timebase_str = self.timebase_var.get()
        tb_map = {
            "16.7 ns": 0, "33.3 ns": 1, "50 ns": 2, "100 ns": 5,
            "200 ns": 11, "500 ns": 29, "1 us": 59, "2 us": 119,
            "5 us": 299, "10 us": 599, "20 us": 1199, "50 us": 2999,
            "100 us": 5999, "200 us": 11999, "500 us": 29999,
            "1 ms": 59999, "2 ms": 119999, "5 ms": 299999
        }
        tb_val = tb_map.get(timebase_str, 0)
        tb_low = tb_val & 0xFF
        tb_mid = (tb_val >> 8) & 0xFF
        tb_high = (tb_val >> 16) & 0xFF

        ns_per_sample = (tb_val + 1) * (1000.0 / 60.0)
        x_data_full = np.arange(self.capture_size) * (ns_per_sample / 1_000_000_000.0)
        
        total_ns = ns_per_sample * self.capture_size
        t2_s = total_ns / 1_000_000_000.0
        if total_ns >= 1_000_000_000:
            unit, time_mult = "s", 1.0
        elif total_ns >= 1_000_000:
            unit, time_mult = "ms", 1e3
        elif total_ns >= 1_000:
            unit, time_mult = "us", 1e6
        else:
            unit, time_mult = "ns", 1e9

        try:
            self.serial_port.reset_input_buffer()
            
            expected_time_s = (tb_val + 1) * (1000.0 / 60.0) * self.capture_size / 1_000_000_000.0
            
            # Send configuration bytes to FPGA (Threshold, Config, Timebase Low, Mid, High)
            self.serial_port.write(bytes([threshold, config_byte, tb_low, tb_mid, tb_high])) 
            
            # FlashyMini's block RAM capture depth + 4 bytes for frequency
            expected_bytes = self.capture_size + 4
            
            # Polling read to stay responsive to UI controls and settings changes
            data = bytearray()
            timeout = max(1.0, expected_time_s + 1.0)
            start_time = time.time()
            
            status_updated = False
            if mode_str == "Auto":
                status_updated = True
                
            while self.is_running and len(data) < expected_bytes:
                # Check if UI settings have changed; if so, abort to instantly apply them
                current_threshold = int(self.display.threshold)
                current_mode = self.mode_var.get()
                current_edge = 1 if self.edge_var.get() == "Falling" else 0
                current_tb = self.timebase_var.get()
                
                if (current_threshold != threshold or 
                    current_mode != mode_str or 
                    current_edge != edge_val or 
                    current_tb != timebase_str):
                    return # Exit cleanly; the outer _run_loop will instantly restart with new settings

                in_waiting = self.serial_port.in_waiting
                if in_waiting > 0:
                    to_read = min(in_waiting, expected_bytes - len(data))
                    data.extend(self.serial_port.read(to_read))
                else:
                    time.sleep(0.01)
                    if not status_updated and (time.time() - start_time > 0.1):
                        self.root.after(0, lambda: self.lbl_run_state.config(text="Waiting", foreground="orange"))
                        status_updated = True
                    
                if time.time() - start_time > timeout:
                    break

            if not self.is_running:
                return

            if len(data) == expected_bytes:
                self.root.after(0, lambda: self.lbl_run_state.config(text="Running", foreground="green"))
                
                freq_bytes = data[-4:]
                freq_val = int.from_bytes(freq_bytes, byteorder='little')
                wave_data = data[:-4]
                
                self.root.after(0, self.update_plot, wave_data, x_data_full, t2_s, unit, time_mult, freq_val)
                
                if mode_str == "Single":
                    self.is_running = False
                    self.root.after(0, lambda: self.btn_run.config(text="Run"))
                    self.root.after(0, lambda: self.lbl_run_state.config(text="Stopped", foreground="red"))
            # If timeout triggers and len < 512, the trigger condition just wasn't met. We silently loop or exit.
        except Exception as e:
            if self.is_running:
                self.is_running = False
                self.root.after(0, lambda: self.btn_run.config(text="Run"))
                self.root.after(0, lambda: self.lbl_run_state.config(text="Stopped", foreground="red"))
        finally:
            if not self.is_running and self.serial_port and self.serial_port.is_open:
                self.root.after(0, lambda: self.btn_run.config(state=tk.NORMAL))

    def update_plot(self, data, x_data, t2_s, unit, time_mult, freq_val=None):
        freq_str = ""
        if freq_val is not None:
            if freq_val > 1_000_000:
                freq_str = f"Freq: {freq_val / 1_000_000:.6f} MHz"
            elif freq_val > 1_000:
                freq_str = f"Freq: {freq_val / 1_000:.3f} kHz"
            elif freq_val > 0:
                freq_str = f"Freq: {freq_val} Hz"
            else:
                freq_str = "Freq: 0 Hz (No Signal)"

        self.display.set_frequency(freq_str)
        self.display.update_timebase(t2_s, unit, time_mult)
        y = np.frombuffer(data, dtype=np.uint8)
        self.display.set_data(x_data, y)

    def upload_bitstream(self):
        if self.is_running:
            messagebox.showwarning("Warning", "Please stop the acquisition before uploading a bitstream.")
            return
            
        filepath = filedialog.askopenfilename(
            title="Select Bitstream",
            filetypes=[("Raw Binary Files", "*.rbf"), ("All Files", "*.*")]
        )
        if not filepath:
            return

        try:
            with open(filepath, "rb") as f:
                rbf_data = f.read()
        except Exception as e:
            messagebox.showerror("Error", f"Failed to read file: {e}")
            return

        # To avoid freezing the UI, run the upload in a separate thread
        threading.Thread(target=self._upload_task, args=(rbf_data,), daemon=True).start()

    def _upload_task(self, rbf_data):
        self.root.after(0, lambda: self.btn_upload.config(state=tk.DISABLED))
        self.root.after(0, lambda: self.btn_run.config(state=tk.DISABLED))
        self.root.after(0, lambda: self.combo_mode.config(state=tk.DISABLED))
        self.root.after(0, lambda: self.combo_edge.config(state=tk.DISABLED))
        self.root.after(0, lambda: self.combo_timebase.config(state=tk.DISABLED))
        self.root.after(0, lambda: self.combo_yaxis.config(state=tk.DISABLED))
        
        try:
            # 1. Un-configure the FPGA by sending a serial break condition for 50ms
            self.serial_port.break_condition = True
            time.sleep(0.05)
            self.serial_port.break_condition = False
            time.sleep(0.05)
            
            # 2. Prepare the bit-banged data
            # For Altera ACEX1K: LSB first, bit 1 -> 0xFF (255), bit 0 -> 0xFE (254)
            upload_bytes = bytearray()
            for byte in rbf_data:
                for j in range(8):
                    bit = (byte >> j) & 1
                    upload_bytes.append(255 if bit == 1 else 254)
            
            # 3. Write data to serial port in chunks
            chunk_size = 4096
            total_bytes = len(upload_bytes)
            for i in range(0, total_bytes, chunk_size):
                self.serial_port.write(upload_bytes[i:i+chunk_size])
                
                # Calculate progress and safely update the UI thread
                progress = (min(i + chunk_size, total_bytes) / total_bytes) * 100
                self.root.after(0, lambda p=progress: self.progress_var.set(p))
                
            self.root.after(0, lambda: messagebox.showinfo("Upload", "Bitstream uploaded successfully!"))
            
        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror("Upload Error", str(e)))
        finally:
            self.root.after(0, lambda: self.progress_var.set(0))
            if self.serial_port and self.serial_port.is_open:
                self.root.after(0, lambda: self.btn_upload.config(state=tk.NORMAL))
                self.root.after(0, lambda: self.btn_run.config(state=tk.NORMAL))
                self.root.after(0, lambda: self.combo_mode.config(state="readonly"))
                self.root.after(0, lambda: self.combo_edge.config(state="readonly"))
                self.root.after(0, lambda: self.combo_timebase.config(state="readonly"))
                self.root.after(0, lambda: self.combo_yaxis.config(state="readonly"))

if __name__ == "__main__":
    root = tk.Tk()
    app = FlashyMiniClient(root)
    root.mainloop()