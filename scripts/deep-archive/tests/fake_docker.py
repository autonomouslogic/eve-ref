"""
Stands in for the docker command, for minisign only. A signature is the hash of the signed file, so a changed file
doesn't verify.
"""

import hashlib
import sys

IMAGE_PREFIX = "jedisct1/minisign@sha256:"


def host_path(path, mounts):
    for target, host in mounts.items():
        if path == target or path.startswith(target + "/"):
            return host + path[len(target) :]
    sys.exit(f"{path} isn't in the container")


def read_mounts(docker_args):
    mounts = {}
    for flag, value in zip(docker_args, docker_args[1:]):
        if flag == "-v":
            host, target, *_options = value.split(":")
            mounts[target] = host
    return mounts


def read(path):
    with open(path, "rb") as f:
        return f.read()


def main(args):
    if args == ["version"]:
        return
    image = next(i for i, arg in enumerate(args) if arg.startswith(IMAGE_PREFIX))
    docker_args, minisign = args[:image], args[image + 1 :]
    if docker_args[docker_args.index("--network") + 1] != "none":
        sys.exit("the container has a network")
    mounts = read_mounts(docker_args)

    def file_of(flag):
        return host_path(minisign[minisign.index(flag) + 1], mounts)

    signature = f"signature {hashlib.sha256(read(file_of('-m'))).hexdigest()}\n".encode()
    if "-S" in minisign:
        read(file_of("-s"))
        print("Password:")
        with open(file_of("-x"), "wb") as f:
            f.write(signature)
    else:
        read(file_of("-p"))
        if read(file_of("-x")) != signature:
            sys.exit("Signature verification failed")
        print("Signature and comment signature verified")


if __name__ == "__main__":
    main(sys.argv[1:])
