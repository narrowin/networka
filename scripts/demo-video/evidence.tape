# Run in a footage directory with the original port-recovery.log and lab-test-report.md.
Output evidence-terminal.mp4
Set Shell bash
Set FontSize 20
Set Columns 133
Set Rows 28
Set Padding 20
Set Framerate 15
Set TypingSpeed 18ms
Set Theme "Catppuccin Mocha"

Hide
Type "export PS1='$ '; clear" Enter
Sleep 500ms
Show
Type 'rg "FAIL +Port state differs" port-recovery.log' Enter
Wait+Screen@10s /ether3 status/
Screenshot port-failure.png
Sleep 10s
Type "clear" Enter
Type "sed -n '1,14p' lab-test-report.md" Enter
Wait+Screen@10s /Longest measured outage/
Screenshot lab-test-report.png
Sleep 13s
