# Glossary

Terms used across the WhisperTrad docs and design notes.

- **Bubble**: the always-on-top, borderless, rounded floating status pill
  (`Bubble` class in `whispertrad.py`). Shows recording / processing / locked /
  error / done / text states purely via colour + animation (Wispr-Flow style).
- **BODY**: side length of the bubble's icon-box square, px.
- **ICON**: draw size of the centred glyph (mic / check / bolt), px.
- **SHADOW**: soft drop shadow padding around the body, px.
- **ring_off**: per-frame offset (px) at which the pulsing halo is drawn around
  the body in recording / processing / locked states.