# FlashyMini Oscilloscope Client

A high-performance, Python-based PC oscilloscope client and custom Verilog FPGA design for the KNJN FlashyMini board. 

This project interfaces with an Altera ACEX1K FPGA over a high-speed 115200 baud serial connection to capture and analyze real-time signals.

## Features
* **Hardware Triggering:** Supports Auto, Normal, and Single capture modes with Rising/Falling edge detection directly in the FPGA logic.
* **Interactive Plotting:** Native Tkinter canvas rendering for buttery-smooth waveform visualization.
* **Deep Zooming:** Select any region on the main display to open a dedicated sub-window featuring cubic-spline interpolation.
* **Hardware Frequency Counter:** An embedded 60MHz hardware counter accurately counts active trigger edges over a 1-second gate.
* **Delta Measurements:** Interactive vertical and horizontal markers to calculate precise $\Delta$T, $\Delta$V, and local frequencies.
* **Analog Calibration:** Supports independent calibration mappings for 1x and 10x oscilloscope probes via a dynamic `calibration.json`.

## Prerequisites
* Python 3.7+
* `pip install -r requirements.txt` (Installs `pyserial`, `numpy`, and `scipy`)

## How to Run
1. Connect the FlashyMini board to your PC via RS232/USB Serial.
2. Run the client interface:
   ```bash
   python client.py
   ```
3. Select your COM port from the top dropdown and click **Connect**.
4. *(If necessary)* Click **Upload RBF** to flash the latest compiled bitstream (`.rbf` file) to the FPGA.
5. Adjust your Timebase and Trigger configurations, then click **Run**!

## Project Structure
* `FlashyMini.v` - The primary Verilog design containing the serial protocol, CDC synchronization, Dual-port RAM capture engine, and Trigger logic.
* `client.py` - The main Python UI application and serial polling engine.
* `oscilloscope_display.py` - Custom interactive Tkinter canvas components for rendering standard and zoomed waveforms.