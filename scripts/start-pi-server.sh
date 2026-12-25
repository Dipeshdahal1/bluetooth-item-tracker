#!/bin/bash
# Creates the tracker server the first time, then opens it so its sign-in questions can be answered. Run as root on the Pi.
set -e
name=macless-haystack
docker container inspect $name >/dev/null 2>&1 || docker create -it --restart unless-stopped --name $name -p 6176:6176 --volume mh_data:/app/endpoint/data christld/macless-haystack >/dev/null
if [ "$(docker inspect -f '{{.State.Running}}' $name)" = true ]; then docker stop $name >/dev/null; fi
exec docker start -ai $name