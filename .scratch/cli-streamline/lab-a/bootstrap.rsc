/system identity set name={{.ShortName}}
/interface bridge add name=lab-bridge protocol-mode=rstp
/interface bridge port add bridge=lab-bridge interface=ether2
/interface bridge port add bridge=lab-bridge interface=ether3
