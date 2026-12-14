\version "2.26.0"
\header { title = "Test 1" tagline = ##f }
\paper { #(set-paper-size "a4") }

% 정답 (오른손): 도 레 미 파 | 솔 라 시 도 | 파# 시♭ 도 레 | 도미솔(화음) 2분음표, 도 2분음표
% 정답 (왼손):   도 레 미 파 | 솔 라 시 도 | 도 솔 도 솔   | 도 1온음표
upper = \relative c' {
  \clef treble \time 4/4
  c4 d e f | g a b c | fis, bes c d | <c, e g>2 c2 \bar "|."
}
lower = \relative c {
  \clef bass \time 4/4
  c4 d e f | g a b c | c, g' c, g' | c,1 \bar "|."
}

\score {
  \new PianoStaff <<
    \new Staff \upper
    \new Staff \lower
  >>
  \layout { }
}
