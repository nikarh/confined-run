#!/bin/bash
# Runs in the container (started by run.sh): installs confined-run, builds the probes, makes a disk of the container,
# boots a VM from it that runs confinement.py, and reports pass/fail.
set -e -o pipefail
VM=/src/vm

if [ -f /src/package.pkg.tar.zst ]; then
	echo "Installing the package"
	pacman -U --noconfirm /src/package.pkg.tar.zst
else
	echo "Installing with make install"
	# The source is read-only here, and the build writes build/
	mkdir /tmp/confined-run
	tar -C /src/confined-run --exclude=./build --exclude=./.git -cf - . | tar -C /tmp/confined-run -xf -
	make -C /tmp/confined-run PREFIX=/usr check install
fi
/usr/bin/confined-run --version

echo "Building the probes"
mkdir -p /opt/test
cc -static -O1 -o /opt/test/reader "$VM/reader.c"
cc -static -O1 -o /opt/test/real "$VM/real.c"
cp "$VM"/{confinement.py,secrets.py,portal-app.py} /opt/test/
# The systemd drop-ins, as the admin installs them. The profiles are loaded by the checks
cp -r /usr/share/doc/confined-run/examples/systemd/. /etc/systemd/system/

echo "Making the disk"
cat > /etc/systemd/system/confinement.service <<-UNIT
	[Unit]
	After=multi-user.target
	[Service]
	Type=oneshot
	ExecStart=/usr/bin/python3 -u /opt/test/confinement.py
	StandardOutput=file:/dev/ttyS0
	StandardError=file:/dev/ttyS0
	[Install]
	WantedBy=multi-user.target
UNIT
systemctl enable -q confinement
echo vm > /etc/hostname
printf '[Match]\nName=en*\n[Network]\nDHCP=yes\n' > /etc/systemd/network/vm.network
systemctl enable -q systemd-networkd
mkdir -p /vm/root/{dev,proc,sys,run,tmp}
tar -C / --one-file-system --exclude=./vm --exclude=./src --exclude=./proc --exclude=./sys \
	--exclude=./dev --exclude=./run --exclude=./tmp --exclude=./var/cache/pacman \
	-cf - . | tar -C /vm/root -xf -
chmod 1777 /vm/root/tmp
mkfs.ext4 -q -d /vm/root /vm/root.img 10G

echo "Booting the VM"
cmdline="root=/dev/vda rw console=ttyS0 quiet loglevel=3 lsm=landlock,lockdown,yama,integrity,apparmor,bpf"
timeout -k 5 900 qemu-system-x86_64 -machine q35 -enable-kvm -cpu host -smp 4 -m 4G \
	-nodefaults -no-reboot -display none \
	-kernel /usr/lib/modules/*/vmlinuz -initrd /boot/initrd-vm -append "$cmdline" \
	-drive file=/vm/root.img,if=virtio,format=raw,snapshot=on \
	-nic user,model=virtio-net-pci -serial stdio | tee /vm/serial

# The VM's exit code can't carry the result, so it comes from the serial output
result=$(grep -a '^RESULT:' /vm/serial | tail -1 | tr -d '\r')
echo
echo "$result"
case "$result" in
*" 0 failed") exit 0 ;;
*) exit 1 ;;
esac
