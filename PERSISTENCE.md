# Keeping your files on the USB stick (persistence)

By default the live system forgets everything at shutdown. To keep /home:

The boot entries already contain the `persistence` option. It does nothing until the stick has a partition labelled `persistence`.

## Option 1, manual (any computer, stick only)
1. Boot CloudDesk from the stick. Open a terminal.
2. `lsblk` and identify the stick (the disk that holds /run/live/medium). Never pick the internal disk.
3. Create a partition in the free space after the ISO on the STICK with gparted or `sudo parted`, ext4, label `persistence`.
4. `sudo mount /dev/sdXN /mnt && echo "/home union" | sudo tee /mnt/persistence.conf && sudo umount /mnt`
5. Reboot from the stick.

## Option 2, script (stick only, asks before acting)
`sudo clouddesk-persistence`

It finds the disk of the live medium itself, uses only free space on it, deletes nothing, and you must type the disk name to confirm. If a `persistence` partition already exists it does nothing.

Note: a stick written with the ISO usually has free space only if it is larger than the ISO (1.9 GB). Use a 8 GB or larger stick.

## Rufus / FAT32 sticks
A file named `persistence` on the same FAT partition as the live files is NOT used: live-boot never scans the partition that holds the live medium. `clouddesk-persistence` therefore creates no file there and says so. With Rufus, remake the stick and set the "Persistent partition size" slider (that makes a separate partition), or write the ISO in DD mode to a bigger stick; then the tool or Rufus provides a partition labelled `persistence`.
