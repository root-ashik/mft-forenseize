import re
import subprocess
from typing import Dict, List, Optional, Union

ADB_PATH = r"C:\Program Files\Oxygen Forensics\Oxygen Forensic Detective\DeviceExtractor\adb\v\v1.0.40\adb.v40\adb.exe"
SHORT_TIMEOUT = 30
DISCOVERY_TIMEOUT = 60
PULL_TIMEOUT = 1800


class ADBManager:
    def __init__(self, adb_path: str = ADB_PATH, short_timeout: int = SHORT_TIMEOUT, discovery_timeout: int = DISCOVERY_TIMEOUT, pull_timeout: int = PULL_TIMEOUT):
        self.adb_path = adb_path
        self.short_timeout = short_timeout
        self.discovery_timeout = discovery_timeout
        self.pull_timeout = pull_timeout

    def run_adb(self, command: Union[str, List[str]], timeout: Optional[int] = None) -> str:
        if isinstance(command, str):
            args = command.split()
        else:
            args = list(command)

        effective_timeout = self.short_timeout if timeout is None else timeout
        adb_command = [self.adb_path] + args
        print(f"[ADB START] {' '.join(adb_command)}")

        try:
            result = subprocess.run(
                adb_command,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            print(f"[ADB TIMEOUT] {' '.join(adb_command)} after {exc.timeout}s")
            raise TimeoutError(f"ADB command timed out after {exc.timeout}s") from exc
        except Exception as exc:
            print(f"[ADB ERROR] {' '.join(adb_command)} :: {exc}")
            return ""

        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            print(f"[ADB ERROR] {' '.join(adb_command)} :: {stderr}")
            return ""

        stdout = result.stdout.strip()
        print(f"[ADB SUCCESS] {' '.join(adb_command)}")
        return stdout

    def is_device_connected(self) -> bool:
        output = self.run_adb("devices", timeout=self.short_timeout)

        print("\n===== ADB DEVICES OUTPUT =====")
        print(output)
        print("==============================\n")

        for line in output.splitlines():
            if "\tdevice" in line:
                return True

        return False

    def get_device_info(self) -> Dict[str, str]:
        info = {
            "model": "Not Connected",
            "manufacturer": "Not Connected",
            "android_version": "Not Connected",
            "serial": "Not Connected",
            "battery": "Not Connected",
            "storage": "Not Connected",
        }

        if not self.is_device_connected():
            return info

        info["model"] = (
            self.run_adb("shell getprop ro.product.model", timeout=self.short_timeout) or "Unknown"
        )

        info["manufacturer"] = (
            self.run_adb("shell getprop ro.product.manufacturer", timeout=self.short_timeout) or "Unknown"
        )

        info["android_version"] = (
            self.run_adb("shell getprop ro.build.version.release", timeout=self.short_timeout) or "Unknown"
        )

        info["serial"] = self.run_adb("get-serialno", timeout=self.short_timeout) or "Unknown"

        battery_output = self.run_adb("shell dumpsys battery", timeout=self.short_timeout)

        match = re.search(r"level:\s*(\d+)", battery_output, re.IGNORECASE)

        if match:
            info["battery"] = f"{match.group(1)}%"
        else:
            info["battery"] = "Unknown"

        output = self.run_adb("shell df /storage/emulated/0", timeout=self.short_timeout)

        try:
            lines = [line.strip() for line in output.splitlines() if line.strip()]
            if len(lines) < 2:
                raise ValueError("No storage data returned")

            parts = lines[1].split()
            if len(parts) < 5:
                raise ValueError("Unexpected storage output format")

            total_kb = float(parts[1])
            used_kb = float(parts[2])
            free_kb = float(parts[3])

            total_gb = total_kb / 1024 / 1024
            used_gb = used_kb / 1024 / 1024
            free_gb = free_kb / 1024 / 1024

            info["storage"] = (
                f"Total: {total_gb:.2f} GB | "
                f"Used: {used_gb:.2f} GB | "
                f"Free: {free_gb:.2f} GB"
            )
        except Exception as e:
            print(f"STORAGE PARSE ERROR: {e}")
            info["storage"] = "Unknown"

        return info


adb_manager = ADBManager()


def run_adb(command):
    return adb_manager.run_adb(command)


def is_device_connected():
    return adb_manager.is_device_connected()


def get_device_info():
    return adb_manager.get_device_info()


if __name__ == "__main__":
    print("ADB Path:", ADB_PATH)
    print("Connected:", is_device_connected())
    print("Device Info:")
    print(get_device_info())

