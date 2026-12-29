set -eu
mkdir -p /state/private /state/state /state/cache /state/lock /state/pid /state/ncalrpc

# The share is writable only when the volume mount is, so one setting controls both.
read_only=yes
if [ -w /media ]; then read_only=no; fi

# [media] is the last section of smb.conf, so the appended line applies to it.
cp /etc/samba/smb.conf /state/smb.conf
printf '  read only = %s\n' "$read_only" >> /state/smb.conf

# A client signs in with the name from the Secret, which maps to the Unix user share.
printf 'share = "%s"\n' "$SMB_USERNAME" > /state/private/users.map
printf '%s\n%s\n' "$SMB_PASSWORD" "$SMB_PASSWORD" |
  pdbedit --configfile=/state/smb.conf --create --user=share --password-from-stdin >/dev/null

exec smbd --foreground --no-process-group --debug-stdout --configfile=/state/smb.conf
