"""Use TShark offline, attributing HCI events only to observed LE connections."""
import argparse
import csv
import json
import subprocess
from collections import Counter
from pathlib import Path


FIELDS = (
    "frame.number", "frame.time_epoch", "frame.interface_id", "bthci_evt.code",
    "bthci_evt.le_meta_subevent", "bthci_evt.status", "bthci_evt.bd_addr",
    "bthci_evt.connection_handle", "bthci_evt.reason", "bthci_cmd.opcode",
    "bthci_cmd.connection_handle", "bthci_cmd.reason", "bthci_acl.chandle",
    "btatt.opcode", "btatt.error_code",
)


def number(value):
    return int(value, 0) if value else None


def decode(capture, tshark, target, output):
    target = target.lower()
    command = [str(tshark), "-n", "-r", str(capture), "-Y",
               "bthci_evt || btatt || bthci_cmd", "-T", "fields",
               "-E", "header=y", "-E", "occurrence=f"]
    for field in FIELDS:
        command.extend(["-e", field])
    counts, connections, links, ended = Counter(), {}, set(), []
    output.mkdir(parents=True, exist_ok=True)
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc, (
            output / "target-hci.csv").open("w", newline="", encoding="utf-8") as dest:
        writer = csv.writer(dest)
        writer.writerow(["frame", "epoch_s", "interface", "handle", "event", "code"])
        for r in csv.DictReader(proc.stdout, delimiter="\t"):
            counts["decoded_frames"] += 1
            iface, event = r["frame.interface_id"], number(r["bthci_evt.code"])
            opcode = number(r["bthci_cmd.opcode"])
            handle = next((number(r[k]) for k in ("bthci_evt.connection_handle",
                          "bthci_cmd.connection_handle", "bthci_acl.chandle") if r[k]), None)
            key = iface, handle
            label, code = None, None
            if opcode == 0x0c03:  # Reset invalidates previous handle assignments.
                links = {k for k in links if k[0] != iface}
            if event == 0x3e and number(r["bthci_evt.le_meta_subevent"]) in (1, 10, 41):
                if number(r["bthci_evt.status"]) == 0 and handle is not None:
                    links.discard(key)
                    if r["bthci_evt.bd_addr"].lower() == target:
                        links.add(key)
                        connections[key] = r["frame.number"]
                        label = "le_connected"
            elif key in links:
                if event == 5:
                    code = r["bthci_evt.reason"]
                    if number(r["bthci_evt.status"]) == 0:
                        label = "disconnect_complete"
                        ended.append({"connected_frame": connections[key],
                                      "disconnected_frame": r["frame.number"], "reason": code or None})
                        links.remove(key)
                elif opcode == 0x0406:
                    label, code = "host_disconnect_command", r["bthci_cmd.reason"]
                elif r["btatt.opcode"]:
                    label, code = "att", r["btatt.opcode"]
                    if number(code) == 1:
                        label, code = "att_error", r["btatt.error_code"]
            if label:
                counts[label] += 1
                writer.writerow([r["frame.number"], r["frame.time_epoch"], iface, handle, label, code])
        if proc.wait():
            raise SystemExit("TShark failed; output is not a complete decode")
    summary = dict(target=target, counts=dict(counts), disconnects=ended,
                   attributed_disconnect=bool(ended))
    (output / "hci-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("capture", "tshark", "target", "output"):
        cli.add_argument(arg, type=str if arg == "target" else Path)
    decode(**vars(cli.parse_args()))
