Output live-pilot.mp4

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
Wait+Screen@22s /recording-ready/
Type "clear" Enter
Sleep 500ms
Show
Type 'jq -r ".groups | map_values(.members | length)" devices.yml' Enter
Wait+Screen@15s /"remaining": 39/
Screenshot counts.png
Sleep 4s
Type 'uv run nw list groups --config devices.yml' Enter
Wait+Screen@15s /Total items: 3/
Screenshot groups.png
Sleep 6s
Type "clear" Enter
Type "ip route get 198.51.100.2" Enter
Wait+Screen@8s /via 198.51.100.9/
Screenshot route.png
Sleep 6s
Type "uv run nw firmware stage batch_01_pilot packages.json upgrade.json --config devices.yml" Enter
Wait+Screen@480s /PASS.*upgrade.json/
Screenshot staged.png
Sleep 5s
Type "uv run nw firmware apply upgrade.json --config devices.yml --lead 55 --max-clock-skew 5 --recovery-deadline 240" Enter
Wait+Screen@40s /Approve the coordinated reboots/
Screenshot approval.png
Sleep 2s
Type "y" Enter
Wait+Screen@420s /schedules confirmed/
Screenshot scheduled.png
Wait+Screen@130s /Verifying RouterOS recovery/
Screenshot recovering.png
Wait+Screen@265s /Firmware recovery passed/
Screenshot recovered.png
Sleep 4s
Type "cat path.log" Enter
Wait+Screen@12s /downstream SSH unreachable via upstream/
Screenshot path.png
Sleep 14s
