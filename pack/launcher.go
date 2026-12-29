// Single Windows GUI entry point. Extract the exact local, versioned runtime once.
package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	_ "embed"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

//go:embed payload.zip
var payload []byte

func unpack(dir string) (string, error) {
	hash := sha256.Sum256(payload)
	dest := filepath.Join(dir, fmt.Sprintf("app-%x", hash[:8]))
	installed := func() bool {
		for _, name := range []string{"main.py", "runtime/pythonw.exe", "runtime/python314.dll", "runtime/packages/PySide6/QtWidgets.pyd"} {
			if _, err := os.Stat(filepath.Join(dest, name)); err != nil {
				return false
			}
		}
		return true
	}
	if installed() {
		return dest, nil
	}
	src, err := zip.NewReader(bytes.NewReader(payload), int64(len(payload)))
	if err != nil {
		return "", err
	}
	tmp, err := os.MkdirTemp(dir, "extract-")
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(tmp)
	for _, f := range src.File {
		if !filepath.IsLocal(f.Name) || !f.Mode().IsRegular() {
			return "", fmt.Errorf("invalid file: %v", f.Name)
		}
		name := filepath.Join(tmp, filepath.FromSlash(f.Name))
		if err = os.MkdirAll(filepath.Dir(name), 0700); err != nil {
			return "", err
		}
		in, err := f.Open()
		if err != nil {
			return "", err
		}
		out, err := os.OpenFile(name, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if err != nil {
			in.Close()
			return "", err
		}
		_, err = io.Copy(out, in)
		in.Close()
		closerr := out.Close()
		if err != nil {
			return "", err
		}
		if closerr != nil {
			return "", closerr
		}
	}
	if err = os.Rename(tmp, dest); err != nil && !installed() {
		return "", err
	}
	return dest, nil
}
func run() error {
	root, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	home := filepath.Join(root, "HueSyncBLE-Community")
	if err = os.MkdirAll(home, 0700); err != nil {
		return err
	}
	dir, err := unpack(home)
	if err != nil {
		return err
	}
	self, err := os.Executable()
	if err != nil {
		return err
	}
	os.Setenv("HUESYNC_EXE", self)
	os.Setenv("QT_PLUGIN_PATH", filepath.Join(dir, "runtime", "packages", "PySide6", "plugins"))
	os.Unsetenv("QT_QPA_PLATFORM_PLUGIN_PATH")
	args := []string{"-B", "-X", "utf8", filepath.Join(dir, "main.py")}
	for _, arg := range os.Args[1:] {
		if arg == "--tray" || arg == "--self-check" {
			args = append(args, arg)
		}
	}
	cmd := exec.Command(filepath.Join(dir, "runtime", "pythonw.exe"), args...)
	cmd.Dir = dir

	return cmd.Run()
}
func main() {
	if err := run(); err != nil {
		msg, _ := syscall.UTF16PtrFromString("Hue Sync BLE failed to start / Ошибка запуска. " + err.Error() + "\nЖурнал в %LOCALAPPDATA%\\HueSyncBLE-Community\\hue.log")
		title, _ := syscall.UTF16PtrFromString("Hue Sync BLE")
		syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(msg)), uintptr(unsafe.Pointer(title)), 16)
		os.Exit(1)
	}
}
