; ============================================================================
; Peek-a-SID: Zero-page layout ($20..$80)
; ============================================================================
ZP_BASE         = $20

TICK_LO         = ZP_BASE + 0       ; 16-bit 200 Hz tick counter
TICK_HI         = ZP_BASE + 1
LFSR_LO         = ZP_BASE + 2       ; 16-bit Galois LFSR for S&H / VCO drift
LFSR_HI         = ZP_BASE + 3
HW_OSC3         = ZP_BASE + 4       ; latched $D41B (OSC3)
HW_ENV3         = ZP_BASE + 5       ; latched $D41C (ENV3)

; Scratch registers
TMP0            = ZP_BASE + 6
TMP1            = ZP_BASE + 7
TMP2            = ZP_BASE + 8
TMP3            = ZP_BASE + 9
PTR_LO          = ZP_BASE + 10
PTR_HI          = ZP_BASE + 11

; Filter state (11-bit cutoff: $000..$7FF)
F_BASE_LO       = ZP_BASE + 12      ; 11-bit base cutoff (0..2047)
F_BASE_HI       = ZP_BASE + 13
F_RES_ROUTE     = ZP_BASE + 14      ; $D417 shadow (res << 4 | voice bits)
F_MODE_VOL      = ZP_BASE + 15      ; $D418 shadow (OFF3 | HP | BP | LP | vol)
F_KEYTRACK      = ZP_BASE + 16      ; 0=off, 1..4 = keytrack amount (from voice 0)

; Software Filter ADSR (11-bit: $000..$7FF)
F_ENV_STATE     = ZP_BASE + 17      ; 0=idle, 1=atk, 2=dec, 3=sus, 4=rel
F_ENV_LO        = ZP_BASE + 18
F_ENV_HI        = ZP_BASE + 19
F_ENV_ATK       = ZP_BASE + 20      ; attack rate (1..255, added << 2 per tick)
F_ENV_DEC       = ZP_BASE + 21      ; decay rate (1..255, sub << 1 per tick)
F_ENV_SUS       = ZP_BASE + 22      ; sustain level (0..255 -> << 3 = 11-bit)
F_ENV_REL       = ZP_BASE + 23      ; release rate (1..255, sub << 1 per tick)
F_ENV_DEPTH     = ZP_BASE + 24      ; shift right 0..3 (0=full, 1=half, 2=quarter, $FF=off)

; Filter LFO & Sample-and-Hold
F_LFO_MODE      = ZP_BASE + 25      ; 0=off, 1=sine, 2=stepped S&H, 3=slew S&H
F_LFO_PHASE     = ZP_BASE + 26
F_LFO_RATE      = ZP_BASE + 27      ; phase increment per tick
F_LFO_DEPTH     = ZP_BASE + 28      ; shift-left / scale (0=off, 1..4)
F_SH_TIMER      = ZP_BASE + 29      ; ticks until next S&H sample
F_SH_RATE       = ZP_BASE + 30      ; ticks between S&H samples
F_SH_SLEW       = ZP_BASE + 31      ; slew shift (1..5, larger = slower glide)
F_SH_TARG_LO    = ZP_BASE + 32      ; signed 16-bit S&H target
F_SH_TARG_HI    = ZP_BASE + 33
F_SH_CUR_LO     = ZP_BASE + 34      ; signed 16-bit S&H current value
F_SH_CUR_HI     = ZP_BASE + 35

; Prophet-5 Poly-Mod ($D41B OSC3 / $D41C ENV3 routing)
; bits: 0=OSC3->Cut, 1=ENV3->Cut, 2=OSC3->V1Freq, 3=ENV3->V1Freq, 4=OSC3->V1PW
POLYMOD_CFG     = ZP_BASE + 36
POLYMOD_DEPTH   = ZP_BASE + 37      ; 0..3 shift scale

; Computed 11-bit cutoff output (for inspection / debugging)
F_CUT_OUT_LO    = ZP_BASE + 38
F_CUT_OUT_HI    = ZP_BASE + 39

; Per-voice state arrays (3 bytes each: voice 0, 1, 2)
V_FREQ_LO       = ZP_BASE + 40      ; 40..42 current 16-bit SID frequency
V_FREQ_HI       = ZP_BASE + 43      ; 43..45
V_TARG_LO       = ZP_BASE + 46      ; 46..48 target 16-bit SID frequency
V_TARG_HI       = ZP_BASE + 49      ; 49..51
V_GLIDE         = ZP_BASE + 52      ; 52..54 0=snap, 1..7=exp glide shift
V_DETUNE        = ZP_BASE + 55      ; 55..57 signed 8-bit fine detune
V_CTRL          = ZP_BASE + 58      ; 58..60 waveform + control shadow ($D404+7x)
V_AD            = ZP_BASE + 61      ; 61..63 Attack/Decay shadow ($D405+7x)
V_SR            = ZP_BASE + 64      ; 64..66 Sustain/Release shadow ($D406+7x)
V_HR_STATE      = ZP_BASE + 67      ; 67..69 hard restart: 3->2->1->0
V_PW_LO         = ZP_BASE + 70      ; 70..72 base 12-bit pulse width
V_PW_HI         = ZP_BASE + 73      ; 73..75
V_PWM_PHASE     = ZP_BASE + 76      ; 76..78 PWM LFO phase
V_PWM_RATE      = ZP_BASE + 79      ; 79..81 PWM LFO rate
V_PWM_DEPTH     = ZP_BASE + 82      ; 82..84 0=off, 1..4=scale
V_WT_ACTIVE     = ZP_BASE + 85      ; 85..87 0=off, 1=running wavetable
V_WT_PTR_LO     = ZP_BASE + 88      ; 88..90 wavetable pointer
V_WT_PTR_HI     = ZP_BASE + 91      ; 91..93
V_WT_IDX        = ZP_BASE + 94      ; 94..96 byte offset into wavetable

SYNTH_ZP_LEN    = 97                ; $20..$80
