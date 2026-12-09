#compdef nw networka network-toolkit

_nw_complete() {
	local -a cmds opts values
	local curcontext="$curcontext" state line
	typeset -A opt_args

	_arguments -C \
		'1:command:->cmds' \
		'--version[Show version information]' \
		'*--inventory[Additional inventory path]:path:_files' \
		'--inventory-prefer[Preferred inventory source]:source:' \
		'(-h --help)'{-h,--help}'[Show help]' \
		'*::args:->args'

	# After the command, words[1] is the command and CURRENT counts from it.
	local cfg i
	for (( i = 2; i < CURRENT; i++ )); do
		[[ $words[i] == (-c|--config) ]] && cfg=$words[i+1]
	done

	case $state in
		cmds)
			values=(${(f)"$(nw __complete --for commands 2>/dev/null)"})
			_describe -t commands 'nw commands' values && return
			;;
		args)
			case $words[1] in
				info)
					local -a devices groups sequences annotated
					if [[ -n "$cfg" ]]; then
						devices=(${(f)"$(nw __complete --for devices --config "$cfg" 2>/dev/null)"})
						groups=(${(f)"$(nw __complete --for groups --config "$cfg" 2>/dev/null)"})
						sequences=(${(f)"$(nw __complete --for sequences --config "$cfg" 2>/dev/null)"})
					else
						devices=(${(f)"$(nw __complete --for devices 2>/dev/null)"})
						groups=(${(f)"$(nw __complete --for groups 2>/dev/null)"})
						sequences=(${(f)"$(nw __complete --for sequences 2>/dev/null)"})
					fi
					annotated=()
					local d g s
					for d in $devices; do annotated+="$d:device"; done
					for g in $groups; do annotated+="$g:group"; done
					for s in $sequences; do annotated+="$s:sequence"; done
					values=($annotated)
					_describe -t targets 'targets' values && return
					;;
				run)
					if (( CURRENT == 2 )); then
						local -a groups devices annotated
						if [[ -n "$cfg" ]]; then
							groups=(${(f)"$(nw __complete --for groups --config "$cfg" 2>/dev/null)"})
							devices=(${(f)"$(nw __complete --for devices --config "$cfg" 2>/dev/null)"})
						else
							groups=(${(f)"$(nw __complete --for groups 2>/dev/null)"})
							devices=(${(f)"$(nw __complete --for devices 2>/dev/null)"})
						fi
						annotated=()
						local g d
						for g in $groups; do annotated+="$g:group"; done
						for d in $devices; do annotated+="$d:device"; done
						values=($annotated)
						_describe -t targets 'targets (groups first)' values && return
					elif (( CURRENT == 3 )); then
						local target=$words[2]
						if [[ -n "$cfg" ]]; then
							values=(${(f)"$(nw __complete --for sequences --device "$target" --config "$cfg" 2>/dev/null)"})
						else
							values=(${(f)"$(nw __complete --for sequences --device "$target" 2>/dev/null)"})
						fi
						_describe -t sequences 'sequences' values && return
					fi ;;
				cli)
					if (( CURRENT == 2 )); then
						local -a groups devices annotated
						if [[ -n "$cfg" ]]; then
							groups=(${(f)"$(nw __complete --for groups --config "$cfg" 2>/dev/null)"})
							devices=(${(f)"$(nw __complete --for devices --config "$cfg" 2>/dev/null)"})
						else
							groups=(${(f)"$(nw __complete --for groups 2>/dev/null)"})
							devices=(${(f)"$(nw __complete --for devices 2>/dev/null)"})
						fi
						annotated=()
						local g d
						for g in $groups; do annotated+="$g:group"; done
						for d in $devices; do annotated+="$d:device"; done
						values=($annotated)
						_describe -t targets 'targets (groups first)' values && return
					fi ;;
				config)
					if (( CURRENT == 2 )); then
						values=("init:Initialize a Networka configuration" "validate:Validate the configuration file" "update:Update framework-provided configuration files")
						_describe -t subcommands 'config subcommands' values && return
					fi ;;
				backup)
					if (( CURRENT == 2 )); then
						values=("config:Backup device configuration")
						_describe -t subcommands 'backup subcommands' values && return
					elif (( CURRENT == 3 && $words[2] == "config" )); then
						if [[ -n "$cfg" ]]; then
							values=(${(f)"$(nw __complete --for devices --config "$cfg" 2>/dev/null)"} ${(f)"$(nw __complete --for groups --config "$cfg" 2>/dev/null)"})
						else
							values=(${(f)"$(nw __complete --for devices 2>/dev/null)"} ${(f)"$(nw __complete --for groups 2>/dev/null)"})
						fi
						_describe -t targets 'targets' values && return
					fi ;;
				firmware)
					if (( CURRENT == 2 )); then
						values=("downgrade:Downgrade RouterOS to an older package" "bios:Upgrade RouterBOOT on RouterBOARD devices" "stage:Upload and verify approved firmware" "apply:Apply staged firmware or resume verification")
						_describe -t subcommands 'firmware subcommands' values && return
					elif (( CURRENT == 3 && ($words[2] == "downgrade" || $words[2] == "bios" || $words[2] == "stage") )); then
						if [[ -n "$cfg" ]]; then
							values=(${(f)"$(nw __complete --for devices --config "$cfg" 2>/dev/null)"} ${(f)"$(nw __complete --for groups --config "$cfg" 2>/dev/null)"})
						else
							values=(${(f)"$(nw __complete --for devices 2>/dev/null)"} ${(f)"$(nw __complete --for groups 2>/dev/null)"})
						fi
						_describe -t targets 'targets' values && return
					fi ;;
				upload)
					if (( CURRENT == 2 )); then
						if [[ -n "$cfg" ]]; then
							values=(${(f)"$(nw __complete --for devices --config "$cfg" 2>/dev/null)"} ${(f)"$(nw __complete --for groups --config "$cfg" 2>/dev/null)"})
						else
							values=(${(f)"$(nw __complete --for devices 2>/dev/null)"} ${(f)"$(nw __complete --for groups 2>/dev/null)"})
						fi
						_describe -t targets 'targets' values && return
					elif (( CURRENT == 3 )); then
						_files && return
					fi ;;
				download)
					if (( CURRENT == 2 )); then
						if [[ -n "$cfg" ]]; then
							values=(${(f)"$(nw __complete --for devices --config "$cfg" 2>/dev/null)"} ${(f)"$(nw __complete --for groups --config "$cfg" 2>/dev/null)"})
						else
							values=(${(f)"$(nw __complete --for devices 2>/dev/null)"} ${(f)"$(nw __complete --for groups 2>/dev/null)"})
						fi
						_describe -t targets 'targets' values && return
					elif (( CURRENT == 4 )); then
						_files -/ && return
					fi ;;
				diff)
					if (( CURRENT == 2 )); then
						if [[ -n "$cfg" ]]; then
							values=(${(f)"$(nw __complete --for devices --config "$cfg" 2>/dev/null)"} ${(f)"$(nw __complete --for groups --config "$cfg" 2>/dev/null)"})
						else
							values=(${(f)"$(nw __complete --for devices 2>/dev/null)"} ${(f)"$(nw __complete --for groups 2>/dev/null)"})
						fi
						_describe -t targets 'targets' values && return
					fi ;;
				list)
					if (( CURRENT == 2 )); then
						values=("devices:List all devices" "groups:List all groups" "sequences:List all sequences")
						_describe -t subcommands 'list subcommands' values && return
					fi ;;
			esac
			;;
	esac
}

_nw_complete "$@"
