import tkinter as tk
import numpy as np
from scipy.interpolate import make_interp_spline

MARKER1_X = "marker1_x"
MARKER2_X = "marker2_x"
MARKER1_Y = "marker1_y"
MARKER2_Y = "marker2_y"
TAG_THRESHOLD = "threshold"
TAG_WAVEFORM = "waveform"
TAG_ZOOM_RECT = "zoom_rect"
TAG_HOVER_TEXT = "hover_text"

class ScopeDisplayBase(tk.Canvas):
    def __init__(self, master, calibration=None, **kwargs):
        kwargs.setdefault('bg', 'black')
        super().__init__(master, **kwargs)
        
        self.calibration = calibration or {
            "Voltage (1x)": {"adc_offset": 62, "adc_voltage_range": 1.33, "adc_steps": 167.0},
            "Voltage (10x)": {"adc_offset": 62, "adc_voltage_range": 13.3, "adc_steps": 167.0}
        }
        self.x_data = np.array([])
        self.y_data = np.array([])
        self.unit = "ns"
        self.time_mult = 1e9
        self.freq_text = ""
        self.y_mode = "ADC"
        
        self.t1 = 0.0
        self.t2 = 1.0
        self.v1 = 0
        self.v2 = 255
        
        self.show_m1x = False
        self.show_m2x = False
        self.show_m1y = False
        self.show_m2y = False
        
        # Relative positions for markers (0.0 to 1.0)
        self.marker1_x = 0.25
        self.marker2_x = 0.75
        self.marker1_y = 0.25
        self.marker2_y = 0.75
        
        self.dragged_item = None
        self.start_x = 0
        self.start_y = 0
        
        self.hover_timer = None
        self.is_hovering = False
        self.last_mouse_x = 0
        self.last_mouse_y = 0
        
        self.bind("<Configure>", self.on_resize)
        self.bind("<ButtonPress-1>", self.on_mouse_down)
        self.bind("<B1-Motion>", self.on_mouse_drag)
        self.bind("<ButtonRelease-1>", self.on_mouse_up)
        self.bind("<Motion>", self.on_mouse_move)
        self.bind("<Leave>", self.on_mouse_leave)

    def on_resize(self, event):
        self.redraw()

    def set_frequency(self, freq_text):
        self.freq_text = freq_text
        self.redraw()

    def set_y_mode(self, mode):
        self.y_mode = mode
        self.redraw()

    def adc_to_voltage(self, adc_val):
        if self.y_mode in self.calibration:
            cal = self.calibration[self.y_mode]
            return (adc_val - cal["adc_offset"]) * (cal["adc_voltage_range"] / cal["adc_steps"])
        return adc_val

    def adc_delta_to_voltage(self, dv):
        if self.y_mode in self.calibration:
            cal = self.calibration[self.y_mode]
            return dv * (cal["adc_voltage_range"] / cal["adc_steps"])
        return dv

    def _val_to_y(self, val):
        h = self.winfo_height()
        if self.v2 <= self.v1: return 0
        return h - ((val - self.v1) / (self.v2 - self.v1)) * h

    def _y_to_val(self, y):
        h = self.winfo_height()
        if h == 0: return self.v1
        val = self.v2 - (y / h) * (self.v2 - self.v1)
        return max(self.v1, min(self.v2, int(val)))

    def get_hits(self, x, y):
        hits = []
        w = self.winfo_width()
        h = self.winfo_height()
        hit_range = 10
        if self.show_m1x and abs(x - self.marker1_x * w) < hit_range: hits.append(MARKER1_X)
        if self.show_m2x and abs(x - self.marker2_x * w) < hit_range: hits.append(MARKER2_X)
        if self.show_m1y and abs(y - self.marker1_y * h) < hit_range: hits.append(MARKER1_Y)
        if self.show_m2y and abs(y - self.marker2_y * h) < hit_range: hits.append(MARKER2_Y)
        return hits

    def clear_hover_text(self):
        if self.hover_timer:
            self.after_cancel(self.hover_timer)
            self.hover_timer = None
        self.is_hovering = False
        self.delete(TAG_HOVER_TEXT)

    def on_mouse_leave(self, event):
        self.clear_hover_text()

    def show_hover_text(self):
        self.hover_timer = None
        self.is_hovering = True
        self.draw_hover_text()

    def draw_hover_text(self):
        self.delete(TAG_HOVER_TEXT)
        if not self.is_hovering: return

        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1: return

        x_frac = self.last_mouse_x / w
        time_val = self.t1 + x_frac * (self.t2 - self.t1)
        time_display = time_val * self.time_mult

        y_val = self._y_to_val(self.last_mouse_y)

        if self.y_mode.startswith("Voltage"):
            v_volts = self.adc_to_voltage(y_val)
            y_str = f"{v_volts:.2f} V"
        else:
            y_str = f"{int(y_val)} ADC"

        text = f"{time_display:.3f} {self.unit},  {y_str}"
        
        text_id = self.create_text(
            self.last_mouse_x + 15, self.last_mouse_y + 15,
            text=text, fill="white", anchor="nw", font=("Arial", 10),
            tags=TAG_HOVER_TEXT
        )
        bbox = self.bbox(text_id)
        if bbox:
            bg_id = self.create_rectangle(bbox[0]-2, bbox[1]-2, bbox[2]+2, bbox[3]+2, 
                                          fill="#222222", outline="white", tags=TAG_HOVER_TEXT)
            self.tag_lower(bg_id, text_id)

    def on_mouse_down(self, event):
        self.clear_hover_text()
        self.start_x = event.x
        self.start_y = event.y
        hits = self.get_hits(event.x, event.y)
        self.dragged_item = hits[0] if hits else None

    def on_mouse_drag(self, event):
        self.clear_hover_text()
        if not self.dragged_item: return
        w = self.winfo_width()
        h = self.winfo_height()
        if self.dragged_item == MARKER1_X:
            self.marker1_x = max(0.0, min(1.0, event.x / w))
        elif self.dragged_item == MARKER2_X:
            self.marker2_x = max(0.0, min(1.0, event.x / w))
        elif self.dragged_item == MARKER1_Y:
            self.marker1_y = max(0.0, min(1.0, event.y / h))
        elif self.dragged_item == MARKER2_Y:
            self.marker2_y = max(0.0, min(1.0, event.y / h))
        self.redraw()

    def on_mouse_up(self, event):
        dx = abs(event.x - self.start_x)
        dy = abs(event.y - self.start_y)
        if dx < 3 and dy < 3:
            hits = self.get_hits(event.x, event.y)
            hits = [h for h in hits if not h.startswith(TAG_THRESHOLD)]
            
            if hits:
                if len(hits) == 1:
                    self.toggle_marker(hits[0], False)
                else:
                    self.show_popup_menu(event.x, event.y, hits, action="Hide")
            else:
                hidden = []
                if not self.show_m1x: hidden.append(MARKER1_X)
                if not self.show_m2x: hidden.append(MARKER2_X)
                if not self.show_m1y: hidden.append(MARKER1_Y)
                if not self.show_m2y: hidden.append(MARKER2_Y)
                
                if len(hidden) == 1:
                    self.place_marker(hidden[0], event.x, event.y)
                elif len(hidden) > 1:
                    self.show_popup_menu(event.x, event.y, hidden, action="Add")
                    
        self.dragged_item = None
        self.on_mouse_move(event)

    def on_mouse_move(self, event):
        if self.dragged_item: return
        hits = self.get_hits(event.x, event.y)
        if hits:
            self.config(cursor="hand2")
        else:
            self.config(cursor="")
            
        self.last_mouse_x = event.x
        self.last_mouse_y = event.y
        self.clear_hover_text()
        self.hover_timer = self.after(1000, self.show_hover_text)

    def show_popup_menu(self, x, y, markers, action):
        menu = tk.Menu(self, tearoff=0)
        names = {
            MARKER1_X: "X Marker 1",
            MARKER2_X: "X Marker 2",
            MARKER1_Y: "Y Marker 1",
            MARKER2_Y: "Y Marker 2"
        }
        for m in markers:
            if action == "Hide":
                menu.add_command(label=f"Hide {names[m]}", command=lambda m=m: self.toggle_marker(m, False))
            else:
                menu.add_command(label=f"Add {names[m]}", command=lambda m=m, cx=x, cy=y: self.place_marker(m, cx, cy))
        menu.tk_popup(self.winfo_rootx() + x, self.winfo_rooty() + y)

    def toggle_marker(self, marker, state):
        if marker == MARKER1_X: self.show_m1x = state
        elif marker == MARKER2_X: self.show_m2x = state
        elif marker == MARKER1_Y: self.show_m1y = state
        elif marker == MARKER2_Y: self.show_m2y = state
        self.redraw()

    def place_marker(self, marker, x, y):
        w = self.winfo_width()
        h = self.winfo_height()
        if w == 0 or h == 0: return
        if marker == MARKER1_X: 
            self.marker1_x = x / w
            self.show_m1x = True
        elif marker == MARKER2_X: 
            self.marker2_x = x / w
            self.show_m2x = True
        elif marker == MARKER1_Y: 
            self.marker1_y = y / h
            self.show_m1y = True
        elif marker == MARKER2_Y: 
            self.marker2_y = y / h
            self.show_m2y = True
        self.redraw()

    def draw_grid(self):
        w = self.winfo_width()
        h = self.winfo_height()
        
        # Draw Grid and Labels
        for i in range(1, 10):
            x = i * w / 10
            self.create_line(x, 0, x, h, fill="#333333", dash=(2, 4))
            val_x = (self.t1 + i * (self.t2 - self.t1) / 10) * self.time_mult
            self.create_text(x + 2, h - 2, text=f"{val_x:.1f} {self.unit}", fill="#aaaaaa", anchor="sw", font=("Arial", 8))
            
            y = i * h / 10
            self.create_line(0, y, w, y, fill="#333333", dash=(2, 4))
            val_y = self.v2 - (i / 10) * (self.v2 - self.v1)
            if self.y_mode.startswith("Voltage"):
                v_volts = self.adc_to_voltage(val_y)
                self.create_text(2, y - 2, text=f"{v_volts:.2f} V", fill="#aaaaaa", anchor="sw", font=("Arial", 8))
            else:
                self.create_text(2, y - 2, text=str(int(val_y)), fill="#aaaaaa", anchor="sw", font=("Arial", 8))
        
    def draw_markers_and_measurements(self):
        w = self.winfo_width()
        h = self.winfo_height()

        # Draw Markers
        if self.show_m1x:
            m1_cx = self.marker1_x * w
            self.create_line(m1_cx, 0, m1_cx, h, fill="#00FF00", dash=(4, 4), width=1.5, tags=MARKER1_X)
        if self.show_m2x:
            m2_cx = self.marker2_x * w
            self.create_line(m2_cx, 0, m2_cx, h, fill="#FFA500", dash=(4, 4), width=1.5, tags=MARKER2_X)
            
        if self.show_m1y:
            m1_cy = self.marker1_y * h
            self.create_line(0, m1_cy, w, m1_cy, fill="#00FF00", dash=(4, 4), width=1.5, tags=MARKER1_Y)
        if self.show_m2y:
            m2_cy = self.marker2_y * h
            self.create_line(0, m2_cy, w, m2_cy, fill="#FFA500", dash=(4, 4), width=1.5, tags=MARKER2_Y)
        
        # Measurements
        dt_str = "ΔT"
        fdt_str = "1/ΔT"
        dv_str = "ΔV"
        freq_str = self.freq_text if self.freq_text else "Freq"

        if self.show_m1x and self.show_m2x:
            m1_t = self.t1 + self.marker1_x * (self.t2 - self.t1)
            m2_t = self.t1 + self.marker2_x * (self.t2 - self.t1)
            dt = abs(m2_t - m1_t)
            dt_display = dt * self.time_mult
            dt_str = f"ΔT: {dt_display:.3f} {self.unit}"
            
            if dt > 0:
                fkHz = (1 / dt) / 1000.0
                fdt_str = f"1/ΔT: {fkHz:.3f} kHz"

        if self.show_m1y and self.show_m2y:
            v1 = self._y_to_val(self.marker1_y * h)
            v2 = self._y_to_val(self.marker2_y * h)
            dv = abs(v2 - v1)
            if self.y_mode.startswith("Voltage"):
                dv_volts = self.adc_delta_to_voltage(dv)
                dv_str = f"ΔV: {dv_volts:.2f} V"
            else:
                dv_str = f"ΔV: {int(dv)}"
        elif self.show_m1x and self.show_m2x:
            v1_w, v2_w = 0, 0
            m1_t = self.t1 + self.marker1_x * (self.t2 - self.t1)
            m2_t = self.t1 + self.marker2_x * (self.t2 - self.t1)
            v1_w = self.get_value_at_time(m1_t)
            v2_w = self.get_value_at_time(m2_t)
            dv = abs(v2_w - v1_w)
            if self.y_mode.startswith("Voltage"):
                dv_volts = self.adc_delta_to_voltage(dv)
                dv_str = f"ΔV: {dv_volts:.2f} V"
            else:
                dv_str = f"ΔV: {int(dv)}"
            
        self.create_text(20, 10, text=dt_str, fill="white", anchor="nw", font=("Courier", 10, "bold"))
        self.create_text(200, 10, text=fdt_str, fill="white", anchor="nw", font=("Courier", 10, "bold"))
        self.create_text(400, 10, text=dv_str, fill="white", anchor="nw", font=("Courier", 10, "bold"))
        self.create_text(520, 10, text=freq_str, fill="white", anchor="nw", font=("Courier", 10, "bold"))

    def get_value_at_time(self, t):
        if len(self.x_data) > 0 and len(self.y_data) > 0:
            if t > self.x_data[-1]:
                dx = self.x_data[1] - self.x_data[0] if len(self.x_data) > 1 else 1e-9
                period = self.x_data[-1] + dx
                t = t % period
            idx = min(np.searchsorted(self.x_data, t), len(self.x_data) - 1)
            return int(self.y_data[idx])
        return 0

    def redraw(self):
        pass

class ZoomDisplay(ScopeDisplayBase):
    def __init__(self, master, x_data, y_data, t1, t2, v1, v2, unit, time_mult, y_mode, calibration, **kwargs):
        super().__init__(master, calibration=calibration, **kwargs)
        
        plot_x = x_data
        plot_y = y_data
        if len(plot_x) > 0 and t2 > plot_x[-1]:
            dx = plot_x[1] - plot_x[0] if len(plot_x) > 1 else 1e-9
            period_time = plot_x[-1] + dx
            num_repeats = int(np.ceil(t2 / period_time))
            if num_repeats > 1:
                if num_repeats * len(plot_x) > 10000:
                    plot_x_new = np.linspace(0, t2, 10000)
                    indices = ((plot_x_new % period_time) / dx).astype(int)
                    indices = np.clip(indices, 0, len(plot_y) - 1)
                    plot_y = plot_y[indices]
                    plot_x = plot_x_new
                else:
                    plot_y = np.tile(plot_y, num_repeats)
                    plot_x = np.arange(len(plot_y)) * dx
                
        self.x_data = plot_x
        self.y_data = plot_y
        self.t1, self.t2 = t1, t2
        self.v1, self.v2 = v1, v2
        if self.v2 <= self.v1:
            self.v2 = self.v1 + 1
        self.unit = unit
        self.time_mult = time_mult
        self.y_mode = y_mode
        
        if len(plot_x) == 0:
            self.plot_x = np.array([])
            self.plot_y = np.array([])
        else:
            idx1 = max(0, np.searchsorted(plot_x, t1) - 1)
            idx2 = min(len(plot_x), np.searchsorted(plot_x, t2) + 2)
            
            zx = plot_x[idx1:idx2]
            zy = plot_y[idx1:idx2]
            
            if 4 <= len(zx) <= 500:
                try:
                    spline = make_interp_spline(zx, zy, k=3)
                    self.plot_x = np.linspace(t1, t2, 500)
                    self.plot_y = spline(self.plot_x)
                except Exception:
                    self.plot_x = zx
                    self.plot_y = zy
            else:
                self.plot_x = zx
                self.plot_y = zy
                
        self.redraw()

    def get_value_at_time(self, t):
        if hasattr(self, 'plot_x') and len(self.plot_x) > 0 and len(self.plot_y) > 0:
            idx = min(np.searchsorted(self.plot_x, t), len(self.plot_x) - 1)
            return int(self.plot_y[idx])
        return super().get_value_at_time(t)

    def redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1: return
        
        self.draw_grid()
        
        if hasattr(self, 'plot_x') and len(self.plot_x) > 0:
            mask = (self.plot_x >= self.t1) & (self.plot_x <= self.t2)
            px = self.plot_x[mask]
            py = self.plot_y[mask]
            
            if len(px) > 1:
                scaled_x = ((px - self.t1) / (self.t2 - self.t1)) * w
                scaled_y = h - ((py - self.v1) / (self.v2 - self.v1)) * h
                
                coords = np.empty((len(scaled_x) * 2,), dtype=float)
                coords[0::2] = scaled_x
                coords[1::2] = scaled_y
                
                self.create_line(coords.tolist(), fill="cyan", width=1.5, tags=TAG_WAVEFORM)
                
        self.draw_markers_and_measurements()
        self.draw_hover_text()

class ZoomWindow(tk.Toplevel):
    def __init__(self, master, x_data, y_data, t1, t2, v1, v2, unit, time_mult, y_mode, calibration):
        super().__init__(master)
        self.title("Zoomed Signal")
        self.geometry("600x400")
        self.resizable(False, False)
        
        self.display = ZoomDisplay(self, x_data, y_data, t1, t2, v1, v2, unit, time_mult, y_mode, calibration, width=600, height=400)
        self.display.pack(fill=tk.BOTH, expand=True)

class OscilloscopeDisplay(ScopeDisplayBase):
    def __init__(self, master, calibration=None, on_threshold_change=None, **kwargs):
        kwargs.setdefault('width', 800)
        kwargs.setdefault('height', 500)
        super().__init__(master, calibration=calibration, **kwargs)
        
        self.on_threshold_change = on_threshold_change
        self.threshold = 128
        
        self.zoom_start_x = 0
        self.zoom_start_y = 0
        self.is_zooming = False
        self.zoom_current_x = 0
        self.zoom_current_y = 0

    def set_data(self, x_data, y_data):
        self.x_data = x_data
        self.y_data = y_data
        self.redraw()

    def update_timebase(self, t2, unit, time_mult):
        self.t1 = 0.0
        self.t2 = t2
        self.unit = unit
        self.time_mult = time_mult
        self.redraw()

    def set_threshold(self, val):
        self.threshold = val
        self.redraw()

    def get_hits(self, x, y):
        hits = super().get_hits(x, y)
        hit_range = 10
        ty = self._val_to_y(self.threshold)
        if abs(y - ty) < hit_range: 
            hits.insert(0, TAG_THRESHOLD)
        return hits

    def on_mouse_down(self, event):
        super().on_mouse_down(event)
        if not self.dragged_item:
            self.zoom_start_x = event.x
            self.zoom_start_y = event.y
            self.zoom_current_x = event.x
            self.zoom_current_y = event.y
            self.is_zooming = True

    def on_mouse_drag(self, event):
        self.clear_hover_text()
        if self.dragged_item == TAG_THRESHOLD:
            self.threshold = self._y_to_val(event.y)
            if self.on_threshold_change:
                self.on_threshold_change(self.threshold)
            self.redraw()
        elif self.dragged_item:
            super().on_mouse_drag(event)
        elif self.is_zooming:
            self.zoom_current_x = event.x
            self.zoom_current_y = event.y
            self.redraw()

    def on_mouse_up(self, event):
        if self.is_zooming:
            self.is_zooming = False
            self.redraw()
            
            x1 = min(self.zoom_start_x, event.x)
            x2 = max(self.zoom_start_x, event.x)
            y1 = min(self.zoom_start_y, event.y)
            y2 = max(self.zoom_start_y, event.y)
            
            if x2 - x1 < 10 or y2 - y1 < 10:
                super().on_mouse_up(event)
                return
                
            w = self.winfo_width()
            
            t1 = self.t1 + (x1 / w) * (self.t2 - self.t1)
            t2 = self.t1 + (x2 / w) * (self.t2 - self.t1)
            
            v1 = self._y_to_val(y2)
            v2 = self._y_to_val(y1)
            
            ZoomWindow(self.master, self.x_data, self.y_data, t1, t2, v1, v2, self.unit, self.time_mult, self.y_mode, self.calibration)
        else:
            super().on_mouse_up(event)

    def redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1: return
        
        self.draw_grid()
        
        # Draw Waveform
        if self.x_data is not None and len(self.x_data) > 0:
            plot_x = self.x_data
            plot_y = self.y_data.astype(float)
            
            # If the screen timebase (t2) is expanded, tile the captured data to fill the screen
            if plot_x[-1] < self.t2:
                dx = plot_x[1] - plot_x[0] if len(plot_x) > 1 else 1e-9
                period_time = plot_x[-1] + dx
                num_repeats = int(np.ceil(self.t2 / period_time))
                if num_repeats > 1:
                    if num_repeats * len(plot_x) > 10000:
                        plot_x_new = np.linspace(0, self.t2, 10000)
                        indices = ((plot_x_new % period_time) / dx).astype(int)
                        indices = np.clip(indices, 0, len(plot_y) - 1)
                        plot_y = plot_y[indices]
                        plot_x = plot_x_new
                    else:
                        plot_y = np.tile(plot_y, num_repeats)
                        plot_x = np.arange(len(plot_y)) * dx

            # Filter to points roughly inside the visible bounds to prevent Tkinter line rendering limits
            idx1 = max(0, np.searchsorted(plot_x, self.t1) - 1)
            idx2 = min(len(plot_x), np.searchsorted(plot_x, self.t2) + 2)
            
            vx = plot_x[idx1:idx2]
            vy = plot_y[idx1:idx2]
            
            if len(vx) > 1:
                scaled_x = ((vx - self.t1) / (self.t2 - self.t1)) * w
                scaled_y = h - ((vy - self.v1) / (self.v2 - self.v1)) * h
                
                coords = np.empty((len(scaled_x) * 2,), dtype=float)
                coords[0::2] = scaled_x
                coords[1::2] = scaled_y
                
                self.create_line(coords.tolist(), fill="cyan", width=1.5, tags=TAG_WAVEFORM)
            
        # Draw Threshold
        ty = self._val_to_y(self.threshold)
        self.create_line(0, ty, w, ty, fill="red", dash=(4, 4), width=1.5, tags=TAG_THRESHOLD)
        
        if self.y_mode.startswith("Voltage"):
            t_volts = self.adc_to_voltage(self.threshold)
            t_text = f"Trig: {t_volts:.2f} V"
        else:
            t_text = f"Trig: {int(self.threshold)}"
            
        self.create_text(5, ty - 5, text=t_text, fill="red", anchor="sw", font=("Arial", 9))
        
        self.draw_markers_and_measurements()
        
        if self.is_zooming:
            self.create_rectangle(
                self.zoom_start_x, self.zoom_start_y, self.zoom_current_x, self.zoom_current_y,
                outline="white", dash=(2, 2), tags=TAG_ZOOM_RECT
            )
        self.draw_hover_text()