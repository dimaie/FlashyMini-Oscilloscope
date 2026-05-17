// Minimal Flashy design
// (c) fpga4fun.com KNJN LLC 2010

// This design demonstrates how to acquire high-speed data from the Flashy board.
// We store the ADC data at high speed into a blockram, and we send it back to the PC at low speed.
// This is a minimal design: one channel only, no trigger, no frequency counter.

// "FlashyMini.c" and "FlashyMini.cpp" are also provided to display the acquired data

//////////////////////////////////////////////////
module FlashyMini(clk, clk_ADC, clk_FC, ADC_dataA, RS232_RxD, RS232_TxD, DAC_control, LED);
    // --- System and Hardware Clocks ---
    input clk;          // Base system clock from the board (25MHz) - Used for UART and overall control
    input clk_ADC;      // High-speed ADC clock (60MHz) - Used for capturing actual signal data
    input clk_FC;       // Flashy comparator output (Ignored in this design, we use digital triggers instead)

    // --- Serial (UART) Communication ---
    input RS232_RxD;    // Receive line from PC
    output RS232_TxD;   // Transmit line to PC

    // --- Analog to Digital Converter (ADC) ---
    input [7:0] ADC_dataA; // 8-bit digital representation of the input analog signal
    //input [7:0] ADC_dataB; // Channel B is available on the hardware but ignored in this minimal design

    // --- Auxiliary Outputs ---
    output DAC_control; // Controls an onboard DAC to set the analog front-end offsets/ranges
    output LED;         // Visual indicator on the board

    // Alias the ADC clock as our primary "Acquisition" clock domain
    wire clk_acq = clk_ADC;

    // =========================================================================
    // 1. PC Configuration Receiver (UART RX)
    // =========================================================================
    // The PC sends a 5-byte configuration packet to instruct the FPGA how to capture data.
    // Byte 0: Trigger Threshold (0-255)
    // Byte 1: Trigger Config (Bit 0: Edge [0=Rise, 1=Fall], Bit 1: Mode [0=Normal/Single, 1=Auto])
    // Bytes 2-4: Timebase counter (21-bit value determining how many 60MHz clock ticks to wait between samples)
    
    wire RxD_data_ready;
    wire [7:0] RxD_data;
    wire RxD_idle;
    
    // Registers to hold the configuration settings received from the PC
    reg [2:0] rx_state = 0;
    reg [7:0] trigger_threshold = 8'd128;
    reg trigger_edge = 0; // 0 = Rising, 1 = Falling
    reg trigger_auto = 1; // 1 = Auto, 0 = Normal/Single
    reg [20:0] timebase = 0;
    
    // Timeout counter to reset the state machine if a packet gets interrupted halfway through.
    // At 25MHz, 250,000 cycles equals 10 milliseconds.
    reg [17:0] rx_timeout = 0;
    
    wire StartAcquisition = (rx_state == 5);

    always @(posedge clk) begin
        // Resync if communication drops mid-packet (~10ms timeout at 25MHz)
        if (rx_state != 0) begin
            rx_timeout <= rx_timeout + 1;
            if (rx_timeout > 18'd250_000) begin
                rx_state <= 0;
                rx_timeout <= 0;
            end
        end else begin
            rx_timeout <= 0;
        end
        
        // State machine to parse the incoming bytes into specific configuration registers
        if (RxD_data_ready) begin
            rx_timeout <= 0;
            if (rx_state == 0) begin
                trigger_threshold <= RxD_data;
                rx_state <= 1;
            end else if (rx_state == 1) begin
                trigger_edge <= RxD_data[0];
                trigger_auto <= RxD_data[1];
                rx_state <= 2;
            end else if (rx_state == 2) begin
                timebase[7:0] <= RxD_data;
                rx_state <= 3;
            end else if (rx_state == 3) begin
                timebase[15:8] <= RxD_data;
                rx_state <= 4;
            end else if (rx_state == 4) begin
                timebase[20:16] <= RxD_data[4:0];
                rx_state <= 5;
            end
        end else if (rx_state == 5) begin
            rx_state <= 0;
        end
    end

    // Instantiate the asynchronous serial receiver module
    async_receiver receiver(
        .clk(clk),
        .RxD(RS232_RxD),
        .RxD_data_ready(RxD_data_ready),
        .RxD_data(RxD_data),
        .RxD_idle(RxD_idle)
    );

    // =========================================================================
    // 2. Clock Domain Crossing (CDC) Synchronization
    // =========================================================================
    // The PC configuration is processed at 25MHz (clk), but the data capture happens at 60MHz (clk_acq).
    // Directly reading flags across domains causes metastable (unpredictable) states.
    // We use a formal "TaskAck" handshake to safely tell the 60MHz domain to start acquiring.
    wire Acquiring;
    reg [9:0] wraddress;
    wire DoneAcquiring = (wraddress == 10'h3FF); // 10'h3FF = 1023 (End of 1024-byte RAM)

    wire AcquisitionDone;
    TaskAck_CrossDomain TaskAck_AcquireADC(
        .clkA(clk),
        .TaskStart_clkA(StartAcquisition),
        .TaskBusy_clkA(),
        .TaskDone_clkA(AcquisitionDone), 
        .clkB(clk_acq),
        .TaskStart_clkB(),
        .TaskBusy_clkB(Acquiring),
        .TaskDone_clkB(DoneAcquiring)
    );

    // =========================================================================
    // 3. Trigger Logic (60 MHz Domain)
    // =========================================================================
    // This constantly compares the incoming ADC data against the threshold to detect an edge.
    reg [10:0] rdaddress = 0;
    reg [7:0] ADC_dataA_reg;
    reg prev_high_reg;
    reg triggered;
    reg [20:0] auto_trigger_cnt;
    reg [20:0] timebase_cnt;

    // "curr_high" is true if the signal is currently above the threshold line
    wire curr_high = (ADC_dataA_reg >= trigger_threshold);

    // Pipelining registers to ensure clean, glitch-free comparisons
    always @(posedge clk_acq) begin
        ADC_dataA_reg <= ADC_dataA;
        prev_high_reg <= curr_high;
    end

    // A valid trigger edge occurs if:
    // - Looking for Falling Edge: Signal WAS above threshold previously, but is NOT currently.
    // - Looking for Rising Edge: Signal WAS NOT above threshold previously, but IS currently.
    wire trigger_condition = trigger_edge ? (prev_high_reg && !curr_high) : (!prev_high_reg && curr_high);

    wire sample_tick = (timebase_cnt == 0);

    always @(posedge clk_acq) begin
        if (~Acquiring) begin
            wraddress <= 0;
            triggered <= 0;
            auto_trigger_cnt <= 0;
            timebase_cnt <= 0;
        end else begin
            // Maintain the timebase counter (This decimate/skips samples to stretch out the time window)
            if (triggered) begin
                if (timebase_cnt == timebase)
                    timebase_cnt <= 0; // We hit the target count, reset and generate a sample_tick
                else
                    timebase_cnt <= timebase_cnt + 1;
            end else begin
                timebase_cnt <= 0; // Keep at 0 so first sample after trigger is immediate
            end

            if (~triggered) begin
                // We are "Waiting" for a trigger. 
                // We intentionally overwrite address 0 constantly so that when a trigger DOES happen,
                // the sample right at the trigger line is guaranteed to be stored at address 0.
                auto_trigger_cnt <= auto_trigger_cnt + 1;
                // Auto-trigger after 20ms (1,200,000 cycles at 60MHz)
                // If 'trigger_auto' is false (Normal/Single mode), this fallback is ignored and it waits forever.
                if (trigger_condition || (trigger_auto && auto_trigger_cnt == 21'd1_200_000)) begin
                    triggered <= 1;
                    wraddress <= 1; 
                end
            end else begin
                if (sample_tick) begin
                    if (wraddress != 10'h3FF) begin
                        wraddress <= wraddress + 10'h1;
                    end
                end
            end
        end
    end

    // =========================================================================
    // 4. Memory Storage (Dual-Port Block RAM)
    // =========================================================================
    wire [7:0] ram_output;
    // Only allow writes if we are acquiring, and either we haven't triggered yet, or it's a valid timebase tick.
    wire ram_wren = Acquiring & (~triggered | sample_tick);

    // Dedicated FPGA silicon memory. 
    // Write port runs at 60MHz (ADC speed), Read port runs at 25MHz (UART speed).
    RAM_8x1024 ADC_RAM(
        .wr_clk(clk_acq),
        .data_in(ADC_dataA_reg),
        .wr_adr(wraddress),
        .wr_en(ram_wren), 
        .rd_clk(clk),
        .data_out(ram_output),
        .rd_adr(rdaddress[9:0]),
        .rd_en(1'b1)
    );

    // =========================================================================
    // 5. Hardware Frequency Counter
    // =========================================================================
    // This counts how many trigger edges occur within exactly a 1-second window.
    // Because it runs at 60MHz, it uses a 60,000,000 cycle gate.
    reg [26:0] fc_cnt = 0;
    reg [26:0] fc_captured = 0;
    reg [25:0] gate_cnt_acq = 0; // 60 MHz = 60,000,000 cycles
    reg capture_ready_acq = 0;

    always @(posedge clk_acq) begin
        if (gate_cnt_acq == 26'd59_999_999) begin
            gate_cnt_acq <= 0;
            fc_captured <= fc_cnt;
            fc_cnt <= 0;
            capture_ready_acq <= ~capture_ready_acq;
        end else begin
            gate_cnt_acq <= gate_cnt_acq + 1;
            if (trigger_condition) begin
                if (fc_cnt != 27'h7FFFFFF) fc_cnt <= fc_cnt + 1;
            end
        end
    end

    // Synchronize the captured 1-second frequency result back into the 25MHz UART clock domain
    reg [2:0] cap_sync = 0;
    reg [26:0] freq_counter_reg = 0;

    always @(posedge clk) begin
        cap_sync <= {cap_sync[1:0], capture_ready_acq};
        if (cap_sync[1] ^ cap_sync[2]) begin
            freq_counter_reg <= fc_captured;
        end
    end

    // =========================================================================
    // 6. Data Transmission to PC (UART TX)
    // =========================================================================
    wire TxD_busy;
    wire SendingToPC = (rdaddress != 0);
    wire dataout_onebyte = ~TxD_busy & (AcquisitionDone | SendingToPC);

    // The protocol sends 1028 bytes total: 1024 bytes of RAM, followed by 4 bytes of Frequency Data
    wire is_freq_byte = (rdaddress[10:2] == 9'b100000000);
    wire [7:0] freq_byte = 
        (rdaddress[1:0] == 2'b00) ? freq_counter_reg[7:0] :
        (rdaddress[1:0] == 2'b01) ? freq_counter_reg[15:8] :
        (rdaddress[1:0] == 2'b10) ? freq_counter_reg[23:16] :
                                    {5'b0, freq_counter_reg[26:24]};

    wire [7:0] txd_data_mux = is_freq_byte ? freq_byte : ram_output;

    async_transmitter async_txd(
        .clk(clk),
        .TxD(RS232_TxD),
        .TxD_start(dataout_onebyte),
        .TxD_busy(TxD_busy),
        .TxD_data(txd_data_mux)
    );

    always @(posedge clk) begin
        if (dataout_onebyte) begin
            if (rdaddress == 11'd1027)
                rdaddress <= 0;
            else
                rdaddress <= rdaddress + 11'h1;
        end
    end

    // =========================================================================
    // 7. Flashy Board DAC Configuration (Analog Offset Control)
    // =========================================================================
	// Some revisions of the Flashy board require the onboard analog offset DAC to be explicitly configured.
    // This logic generates a serial bitstream to initialize the DAC to maximum range values.
	wire [7:0] DAC_regdata[3:0];
	assign DAC_regdata[0] = 8'b11000000;  // minimum values (corresponds to maximum vertical pos + maximum range)
	assign DAC_regdata[1] = 8'b10000000;
	assign DAC_regdata[2] = 8'b11000000;
	assign DAC_regdata[3] = 8'b10000000;
	parameter psdac = 8;

	reg [17:0] DAC_cnt;
	always @(posedge clk) begin
		DAC_cnt <= DAC_cnt + 1;
	end

	wire [15:0] DAC_data = {5'b11111, DAC_cnt[psdac+9:psdac+8], 1'b1, DAC_regdata[DAC_cnt[psdac+9:psdac+8]]};
	reg DAC_control;

	always @(posedge clk) begin
		DAC_control <= &DAC_cnt[psdac+7:psdac+5] & (&DAC_cnt[psdac:1] ? ~DAC_cnt[0] : DAC_data[~DAC_cnt[psdac+4:psdac+1]]);
	end

	///////////////////////////////////
	assign LED = SendingToPC;
endmodule



////////////////////////////////////////////////////////////////////////
// module RAM_8x1024
// Dual-port RAM, 8 bits wide, 1024 bytes deep, Altera style

module RAM_8x1024(wr_adr, data_in, wr_clk, wr_en, rd_adr, data_out, rd_clk, rd_en);
    // This module encapsulates Altera's MegaWizard 'lpm_ram_dp' component.
    // It maps standard dual-port RAM inputs/outputs into the proprietary underlying hardware primitive.
    input  [9:0] wr_adr;   // 10-bit address allows for 1024 unique bytes
    input  [7:0] data_in;
    input        wr_clk;
    input        wr_en;

    input  [9:0] rd_adr;
    output [7:0] data_out;
    input        rd_clk;
    input        rd_en;

    lpm_ram_dp RAM (
        .wraddress(wr_adr),
        .data(data_in),
        .wrclock(wr_clk),
        .wren(wr_en), 
        .rdaddress(rd_adr),
        .q(data_out),
        .rdclock(rd_clk),
        .rdclken(rd_en)
    );

    defparam
        RAM.lpm_width = 8,
        RAM.lpm_widthad = 10,
        RAM.rd_en_used = "TRUE",
        RAM.lpm_indata = "REGISTERED",
        RAM.lpm_wraddress_control = "REGISTERED",
        RAM.lpm_rdaddress_control = "REGISTERED",
        RAM.lpm_outdata = "REGISTERED",
        RAM.use_eab = "ON";

endmodule



////////////////////////////////////////////////////////////////////////
// module TaskAck_CrossDomain
// Allows waiting for a task to be completed in a different clock domain
// See http://www.fpga4fun.com/CrossClockDomain.html
// 
// How it works:
// 1. The Requesting domain (clkA) toggles a flag to start the task.
// 2. The Receiving domain (clkB) notices the toggle by passing it through a 3-stage flip-flop synchronizer (to prevent metastability).
// 3. The Receiving domain performs its task, and when done, copies the original toggle value back to the A-domain.
// 4. The Requesting domain sees the returned toggle (also passed through a synchronizer) and knows the task is complete.

module TaskAck_CrossDomain(
    clkA, TaskStart_clkA, TaskBusy_clkA, TaskDone_clkA, 
    clkB, TaskStart_clkB, TaskBusy_clkB, TaskDone_clkB
);

// clkA domain signals
    input clkA;
    input TaskStart_clkA;
    output TaskBusy_clkA;
    output TaskDone_clkA;

// clkB domain signals
    input clkB;
    output TaskBusy_clkB;
    output TaskStart_clkB;
    input TaskDone_clkB;

    reg FlagToggle_clkA;
    reg FlagToggle_clkB;
    reg Busyhold_clkB;
    reg [2:0] SyncA_clkB;
    reg [2:0] SyncB_clkA;

    always @(posedge clkA) begin
        if (TaskStart_clkA & ~TaskBusy_clkA) begin
            FlagToggle_clkA <= ~FlagToggle_clkA;
        end
    end

    always @(posedge clkB) begin
        SyncA_clkB <= {SyncA_clkB[1:0], FlagToggle_clkA};
    end

    assign TaskStart_clkB = (SyncA_clkB[2] ^ SyncA_clkB[1]);
    assign TaskBusy_clkB = TaskStart_clkB | Busyhold_clkB;

    always @(posedge clkB) begin
        Busyhold_clkB <= ~TaskDone_clkB & TaskBusy_clkB;
    end

    always @(posedge clkB) begin
        if (TaskBusy_clkB & TaskDone_clkB) begin
            FlagToggle_clkB <= FlagToggle_clkA;
        end
    end

    always @(posedge clkA) begin
        SyncB_clkA <= {SyncB_clkA[1:0], FlagToggle_clkB};
    end

    assign TaskBusy_clkA = FlagToggle_clkA ^ SyncB_clkA[2];
    assign TaskDone_clkA = SyncB_clkA[2] ^ SyncB_clkA[1];

endmodule

////////////////////////////////////////////////////////
module async_receiver(
    input clk,
    input RxD,                      // Incoming asynchronous serial line
    output reg RxD_data_ready = 0,
    output reg [7:0] RxD_data = 0,  // data received, valid only (for one clock cycle) when RxD_data_ready is asserted

    output RxD_idle,                // asserted when no data has been received for a while
    output reg RxD_endofpacket = 0  // asserted for one clock cycle when a packet has been detected (i.e. RxD_idle is going high)
);
    parameter ClkFrequency = 25000000; // 25MHz
    parameter Baud = 115200;

    // we oversample the RxD line to capture each RxD data bit at the "right" time
    parameter Oversampling = 8;  // default is 8 times oversampling (use 16 for higher quality reception, must be a power of 2)

    `ifdef ASSERT
    assert(ClkFrequency >= Baud * Oversampling);  // frequency high enough for current baud rate and oversampling?
    assert(Oversampling >= 8 && ((Oversampling & (Oversampling - 1)) == 0));  // invalid oversampling value?
    `endif

    ////////////////////////////////
    reg [3:0] RxD_state = 0;

    `ifdef SIMULATION
    // Simplified fast-path for simulation testbenches
    wire RxD_bit = RxD;
    wire sampleNow = 1'b1;  // receive one bit per clock cycle

    `else
    // Generate a tick that fires 8 times per expected baud rate bit window
    wire OversamplingTick;
    BaudTickGen #(
        .ClkFrequency(ClkFrequency),
        .Baud(Baud),
        .Oversampling(Oversampling)
    ) tickgen (
        .clk(clk),
        .enable(1'b1),
        .tick(OversamplingTick)
    );

    // Synchronize RxD to our clk domain to prevent metastability from asynchronous external inputs
    reg [1:0] RxD_sync = 2'b11;
    always @(posedge clk) begin
        if (OversamplingTick) begin
            RxD_sync <= {RxD_sync[0], RxD};
        end
    end

    // Filter the signal: require multiple consistent samples to officially flip the RxD_bit value (Debouncing)
    reg [1:0] Filter_cnt = 2'b11;
    reg RxD_bit = 1'b1;

    always @(posedge clk) begin
        if (OversamplingTick) begin
            if (RxD_sync[1] == 1'b1 && Filter_cnt != 2'b11) begin
                Filter_cnt <= Filter_cnt + 1'd1;
            end else if (RxD_sync[1] == 1'b0 && Filter_cnt != 2'b00) begin
                Filter_cnt <= Filter_cnt - 1'd1;
            end

            if (Filter_cnt == 2'b11) begin
                RxD_bit <= 1'b1;
            end else if (Filter_cnt == 2'b00) begin
                RxD_bit <= 1'b0;
            end
        end
    end

    // Decide when is the good time to sample the RxD line (Usually exactly in the middle of the bit period)
    function integer log2(input integer v);
        begin
            log2 = 0;
            while (v >> log2) begin
                log2 = log2 + 1;
            end
        end
    endfunction

    localparam l2o = log2(Oversampling);
    reg [l2o-2:0] OversamplingCnt = 0;

    always @(posedge clk) begin
        if (OversamplingTick) begin
            OversamplingCnt <= (RxD_state == 0) ? 1'd0 : OversamplingCnt + 1'd1;
        end
    end

    wire sampleNow = OversamplingTick && (OversamplingCnt == Oversampling / 2 - 1);
    `endif

    // Now we can accumulate the RxD bits in a shift-register
    always @(posedge clk) begin
        case (RxD_state)
            4'b0000: if (~RxD_bit) RxD_state <= `ifdef SIMULATION 4'b1000 `else 4'b0001 `endif; // start bit found?
            4'b0001: if (sampleNow) RxD_state <= 4'b1000; // sync start bit to sampleNow
            4'b1000: if (sampleNow) RxD_state <= 4'b1001; // bit 0
            4'b1001: if (sampleNow) RxD_state <= 4'b1010; // bit 1
            4'b1010: if (sampleNow) RxD_state <= 4'b1011; // bit 2
            4'b1011: if (sampleNow) RxD_state <= 4'b1100; // bit 3
            4'b1100: if (sampleNow) RxD_state <= 4'b1101; // bit 4
            4'b1101: if (sampleNow) RxD_state <= 4'b1110; // bit 5
            4'b1110: if (sampleNow) RxD_state <= 4'b1111; // bit 6
            4'b1111: if (sampleNow) RxD_state <= 4'b0010; // bit 7
            4'b0010: if (sampleNow) RxD_state <= 4'b0000; // stop bit
            default: RxD_state <= 4'b0000;
        endcase
    end

    always @(posedge clk) begin
        if (sampleNow && RxD_state[3]) begin
            RxD_data <= {RxD_bit, RxD_data[7:1]};
        end
    end

    always @(posedge clk) begin
        RxD_data_ready <= (sampleNow && RxD_state == 4'b0010 && RxD_bit);  // make sure a stop bit is received
    end

    reg [l2o+1:0] GapCnt = 0;
    always @(posedge clk) begin
        if (RxD_state != 0) begin
            GapCnt <= 0;
        end else if (OversamplingTick & ~GapCnt[log2(Oversampling)+1]) begin
            GapCnt <= GapCnt + 1'h1;
        end
    end

    assign RxD_idle = GapCnt[l2o+1];

    always @(posedge clk) begin
        RxD_endofpacket <= OversamplingTick & ~GapCnt[l2o+1] & &GapCnt[l2o:0];
    end

endmodule

////////////////////////////////////////////////////////
module BaudTickGen(
    input clk, enable,
    output tick  // generate a tick at the specified baud rate * oversampling
);
    // This uses a Phase Accumulator (Fractional Clock Divider) approach.
    // It allows generating extremely accurate arbitrary frequencies (like 115200 Hz) from an integer clock (25 MHz)
    parameter ClkFrequency = 25000000;
    parameter Baud = 115200;
    parameter Oversampling = 1;

    function integer log2(input integer v);
        begin
            log2 = 0;
            while (v >> log2) begin
                log2 = log2 + 1;
            end
        end
    endfunction

    localparam AccWidth = log2(ClkFrequency / Baud) + 8;  // +/- 2% max timing error over a byte
    reg [AccWidth:0] Acc = 0;
    localparam ShiftLimiter = log2(Baud * Oversampling >> (31 - AccWidth));  // this makes sure Inc calculation doesn't overflow
    localparam Inc = ((Baud * Oversampling << (AccWidth - ShiftLimiter)) + (ClkFrequency >> (ShiftLimiter + 1))) / (ClkFrequency >> ShiftLimiter);

    always @(posedge clk) begin
        if (enable) begin
            Acc <= Acc[AccWidth-1:0] + Inc[AccWidth:0];
        end else begin
            Acc <= Inc[AccWidth:0];
        end
    end

    assign tick = Acc[AccWidth];

endmodule


////////////////////////////////////////////////////////
////////////////////////////////////////////////////////
module async_transmitter(
    input clk,
    input TxD_start,       // assert for one clock to transmit TxD_data[]
    input [7:0] TxD_data,  // We latch TxD_data[] internally when "TxD_start" is asserted,
                           // ensuring the sender does not need to hold it valid during the whole transmission.
    output TxD,
    output TxD_busy
);
    parameter ClkFrequency = 25000000; // 25MHz
    parameter Baud = 115200;

    `ifdef ASSERT
    assert(ClkFrequency >= Baud * 8 || (ClkFrequency % Baud == 0));  // frequency is compatible with Baud rate?
    `endif

    ////////////////////////////////
    `ifdef SIMULATION
    // Faster tick for logic simulation
    wire BitTick = 1'b1;  // output one bit per clock cycle
    `else
    wire BitTick;
    BaudTickGen #(
        .ClkFrequency(ClkFrequency),
        .Baud(Baud)
    ) tickgen (
        .clk(clk),
        .enable(TxD_busy),
        .tick(BitTick)
    );
    `endif

    reg [3:0] TxD_state = 0;
    wire TxD_ready = (TxD_state == 0);
    assign TxD_busy = ~TxD_ready;

    reg [7:0] TxD_shift = 0;

    // The state machine shifts out the Start bit (0), 8 Data bits, and then two Stop bits (1).
    always @(posedge clk) begin
        if (TxD_ready & TxD_start) begin
            TxD_shift <= TxD_data;
        end else if (TxD_state[3] & BitTick) begin
            TxD_shift <= (TxD_shift >> 1);
        end

        case (TxD_state)
            4'b0000: if (TxD_start) TxD_state <= 4'b0100;
            4'b0100: if (BitTick) TxD_state <= 4'b1000;  // start bit
            4'b1000: if (BitTick) TxD_state <= 4'b1001;  // bit 0
            4'b1001: if (BitTick) TxD_state <= 4'b1010;  // bit 1
            4'b1010: if (BitTick) TxD_state <= 4'b1011;  // bit 2
            4'b1011: if (BitTick) TxD_state <= 4'b1100;  // bit 3
            4'b1100: if (BitTick) TxD_state <= 4'b1101;  // bit 4
            4'b1101: if (BitTick) TxD_state <= 4'b1110;  // bit 5
            4'b1110: if (BitTick) TxD_state <= 4'b1111;  // bit 6
            4'b1111: if (BitTick) TxD_state <= 4'b0010;  // bit 7
            4'b0010: if (BitTick) TxD_state <= 4'b0011;  // stop1
            4'b0011: if (BitTick) TxD_state <= 4'b0000;  // stop2
            default: if (BitTick) TxD_state <= 4'b0000;
        endcase
    end

    assign TxD = (TxD_state < 4) | (TxD_state[3] & TxD_shift[0]);  // put together the start, data and stop bits

endmodule
