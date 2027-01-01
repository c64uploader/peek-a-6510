; The song: 16 bars of 16 rows. To compose, edit only this file.

SPEED_ROW = 7               ; frames per row

; Notes: 0 = C-1
C_ = 0
D_ = 2
E_ = 4
F_ = 5
G_ = 7
A_ = 9
B_ = 11
O4 = 36
O5 = 48

; Voice 1: kick and bass. Voice 2: chords, snare and hi-hat (a hat only borrows the
; waveform for 2 frames, so the chord rings on)
rhythm1:
    .byte KICK, 0, BASS, 0, BASS, 0, OCT, BASS, KICK, 0, BASS, 0, BASS, 0, BASS, OCT
    .byte KICK, 0, BASS, 0, BASS, 0, OCT, BASS, KICK, 0, KICK, 0, BASS, 0, OCT, BASS
    .byte KICK, 0, BASS, 0, 0, 0, OCT, 0, KICK, 0, BASS, 0, 0, OCT, BASS, 0
rhythm2:
    .byte CHORD, 0, HAT, 0, SNARE, 0, CHORD, 0, HAT, 0, CHORD, 0, SNARE, 0, CHORD, HAT
    .byte CHORD, 0, HAT, 0, SNARE, 0, CHORD, 0, HAT, 0, CHORD, 0, SNARE, 0, SNARE, SNARE
    .byte CHORD, 0, 0, 0, HAT, 0, 0, 0, SNARE, 0, CHORD, 0, HAT, 0, 0, 0
bar_rhythm:
    .byte 0, 0, 0, 16, 0, 0, 0, 16, 32, 32, 32, 32, 0, 0, 0, 16
bar_root:                   ; Am F C G  Am Em F G
    .repeat 2
        .byte 12+A_, 12+F_, 24+C_, 12+G_, 12+A_, 12+E_, 12+F_, 12+G_
    .endrepeat
bar_chord:
    .repeat 2
        .byte 0, 3, 6, 9, 0, 12, 3, 9
    .endrepeat
chord_notes:                ; above middle C, where fast arpeggios stay clear
    .byte O4+A_, O5+C_, O5+E_       ; Am
    .byte O4+A_, O5+C_, O5+F_       ; F
    .byte O4+G_, O5+C_, O5+E_       ; C
    .byte O4+G_, O4+B_, O5+D_       ; G
    .byte O4+G_, O4+B_, O5+E_       ; Em
lead_notes:                 ; 256 rows
    .byte O5+E_, 6, O5+D_, 2, O5+C_, 4, O4+A_, 4
    .byte O5+C_, 6, O5+D_, 2, O4+A_, 8
    .byte O4+G_, 4, O5+C_, 4, O5+E_, 6, O5+D_, 2
    .byte O5+D_, 10, 0, 6
    .byte O5+E_, 6, O5+G_, 2, O5+A_, 4, O5+G_, 4
    .byte O5+E_, 8, O5+D_, 4, O4+B_, 4
    .byte O5+C_, 6, O5+D_, 2, O5+C_, 4, O4+A_, 4
    .byte O4+B_, 10, 0, 6
    .byte O4+A_, 8, O5+C_, 8
    .byte O4+A_, 12, 0, 4
    .byte O4+G_, 8, O5+E_, 8
    .byte O5+D_, 12, 0, 4
    .byte O5+C_, 8, O5+E_, 8
    .byte O4+B_, 12, 0, 4
    .byte O4+A_, 6, O5+C_, 6, O5+F_, 4
    .byte O5+D_, 8, O4+B_, 8
lead_end:
