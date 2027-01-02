# EVE Ref EVE Online Deep Archive #{sequence}
This torrent contains EVE Online data from [data.everef.net](https://data.everef.net/), dated up to {cutoff}.
See [the docs](https://docs.everef.net/datasets/deep-archive.html) for more information.

Fly Safe o7

## Verifying the files
Your torrent client checks the files when it downloads them. You can also check that they come from EVE Ref.
`{id}.sha256` has the SHA-256 checksum of each file, and `{id}.sha256.minisig` is its
[minisign](https://jedisct1.github.io/minisign/) signature.

Verify the signature, then the files:
```
minisign -Vm {id}.sha256 -P RWTxrmJ0f1feiHhWrnI/WUEf/18UaRb2aFgif8+y2Q8YR1JGa1pj4juk
sha256sum -c {id}.sha256
```

To verify the signature with Docker:
```
docker run --rm -v "$PWD:/data" jedisct1/minisign -Vm /data/{id}.sha256 -P RWTxrmJ0f1feiHhWrnI/WUEf/18UaRb2aFgif8+y2Q8YR1JGa1pj4juk
```

The public key is published at [everef.net/.well-known/minisign.pub](https://everef.net/.well-known/minisign.pub).

## Index snapshot
`{id}-index.tar.xz` has the `index.json` file of every data.everef.net folder that this torrent has files from.
They describe each file, with its size, times, type and sequence number.

## Licence
EVE Online and the EVE logo are the registered trademarks of CCP hf. All rights are reserved worldwide.
All other trademarks are the property of their respective owners. EVE Online, the EVE logo, EVE and all
associated logos and designs are the intellectual property of CCP hf. All artwork, screenshots,
characters, vehicles, storylines, world facts or other recognizable features of the intellectual property
relating to these trademarks are likewise the intellectual property of CCP hf. CCP hf. has granted
permission to EVE Ref to use EVE Online and all associated logos and designs for promotional and
information purposes on its website but does not endorse, and is not in any way affiliated with, EVE Ref.
CCP is in no way responsible for the content on or functioning of this website, nor can it be liable for
any damage arising from the use of this website.
