Output verified-versions.mp4

Set Shell bash
Set FontSize 20
Set Columns 133
Set Rows 28
Set Padding 20
Set Framerate 15
Set TypingSpeed 18ms
Set Theme "Catppuccin Mocha"

Hide
Type 'exec bash -lc "${NETWORKA_DEMO_SHELL:?Select the disposable lab shell first}"' Enter
Wait+Screen@20s /recording-ready/
Type "clear" Enter
Sleep 500ms
Show
Type 'uv run nw run batch_01_pilot ":put [/system/resource/get version]" --config devices.yml'
Enter
Wait+Screen@30s /2 succeeded, 0 failed/
Screenshot versions.png
Sleep 10s
