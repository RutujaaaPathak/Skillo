# Live video between networks (coturn)

A student's camera normally goes straight to the teacher's browser. On the same network, such as a school lab, that needs no relay. When they are on different networks, some firewalls and mobile networks block it, and the teacher sees "Could not connect". A relay fixes that: both browsers connect to it and it passes the video along. The video stays encrypted between the two browsers, so the relay cannot see it.

[coturn](https://github.com/coturn/coturn) is free and open source. Skillo works without it.

## What you need

- A Linux server with a public IP address. It can be the one that runs Skillo.
- These ports open in the firewall:
  - 3478, UDP and TCP
  - 5349, TCP (the encrypted way in)
  - 49160 to 49999, UDP
- Enough network traffic. Each student watched through the relay uses about 0.45 Mbit/s into it and the same out of it. Students nobody is watching use none.

## With Docker

For a Skillo that runs with `compose.yaml` on a Linux server and already opens on its https address.

1. Make a secret:

   ```
   openssl rand -hex 32
   ```

2. In the `.env` next to `compose.yaml`, set:

   ```
   TURN_SECRET=the secret from step 1
   COMPOSE_PROFILES=relay
   ```

3. Run `docker compose up -d`.

The relay uses Skillo's own address and certificate, finds the server's public IP address, and takes over the certificate when it is renewed. `docker compose logs coturn` shows a line such as "Relay for exams.example.org at 203.0.113.5, with a certificate." If the IP address is wrong, set `RELAY_IP` in `.env`.

Docker Desktop (Windows and Mac) is not suitable for the relay.

## Without Docker

The server needs a name, such as `turn.example.org`, that points to its address.

1. Install it (Ubuntu or Debian):

   ```
   sudo apt install coturn
   ```

2. Make a secret and keep it for steps 3 and 5:

   ```
   openssl rand -hex 32
   ```

3. Copy `turnserver.conf.example` to `/etc/turnserver.conf` on the server and change the lines marked CHANGE.

4. Start it, now and after every restart of the server:

   ```
   sudo systemctl enable coturn
   sudo systemctl restart coturn
   ```

5. Tell Skillo about it in `Backend/.env`, then restart the backend:

   ```
   TURN_URLS=["turn:turn.example.org:3478","turn:turn.example.org:3478?transport=tcp"]
   TURN_SECRET=the secret from step 2
   ```

   With a certificate, add `"turns:turn.example.org:5349?transport=tcp"` to the list. It gets through more firewalls. A network that only allows port 443 can still block it.

## Check it

From another computer that has coturn installed:

```
turnutils_uclient -y -W "the secret" exams.example.org
```

It should end without errors and show no lost packets.

## How the logins work

The secret stays on the two servers. For every camera connection Skillo makes a new login that ends after 12 hours, and coturn can check it without knowing Skillo's users. Change the secret in both places to end all of them at once.
