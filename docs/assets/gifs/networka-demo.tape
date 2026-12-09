# Renders docs/assets/gifs/networka-demo.gif, the demo in the README.
#
# Run from the repository root:
#
#   PATH="$PWD/.venv/bin:$PATH" vhs docs/assets/gifs/networka-demo.tape
#
# It needs VHS 2, the two RouterOS switches of the lab reachable as
# .scratch/demo-recording/config/devices/devices.yml names them, and
# NW_USER_DEFAULT and NW_PASSWORD_DEFAULT in the environment.

Output docs/assets/gifs/networka-demo.gif

Require nw

Set Shell bash
Set FontSize 15
Set Columns 118
Set Rows 22
Set Padding 18
Set Framerate 20
Set TypingSpeed 30ms
Set Theme "Catppuccin Mocha"

Hide
Type "cd .scratch/demo-recording && rm -rf saved && export PS1='$ ' && clear" Enter
Sleep 500ms
Show

Type 'nw run mlag_pair "/system/identity/print"' Sleep 400ms Enter
Wait+Screen@60s /Duration/
Sleep 3s

Hide
Type "clear" Enter
Sleep 300ms
Show

Type "nw intent run intent.yaml --save saved" Sleep 400ms Enter
Wait+Screen@60s /Evidence saved/
Sleep 4s

Hide
Type "clear" Enter
Sleep 300ms
Show

Type "nw intent replay saved" Sleep 400ms Enter
Wait+Screen@60s /Intent verdict/
Sleep 4s
