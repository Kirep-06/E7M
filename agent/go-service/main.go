package main

import (
	"fmt"
	"os"
	"runtime"
	"runtime/debug"

	"e7m/agent/go-service/pkg/fsutil"
	"e7m/agent/go-service/pkg/i18n"
	"e7m/agent/go-service/pkg/parentwatch"
	"e7m/agent/go-service/pkg/pienv"
	"github.com/rs/zerolog/log"
)

const usage = "Usage: go-service <identifier> (CI sample)"

func main() {
	if _, ok := os.LookupEnv("GOTRACEBACK"); !ok {
		debug.SetTraceback("crash")
	}
	debug.SetPanicOnFault(true)

	if _, err := fsutil.InstallDir(); err != nil {
		log.Fatal().Err(err).Msg("Failed to resolve install directory")
	}

	if _, err := fsutil.UserDataDir(); err != nil {
		log.Fatal().Err(err).Msg("Failed to resolve user data directory")
	}

	logFile, err := initLogger()
	if err != nil {
		log.Fatal().
			Err(err).
			Msg("Failed to initialize logger")
	}
	defer func() {
		if err := logFile.Close(); err != nil {
			// 日志输出本身依赖 logFile，关闭失败时只写标准错误。
			fmt.Fprintf(os.Stderr, "Failed to close log file: %v\n", err)
		}
	}()

	installDir, _ := fsutil.InstallDir()
	userDataDir, _ := fsutil.UserDataDir()
	log.Info().
		Str("install_dir", installDir).
		Str("user_data_dir", userDataDir).
		Msg("path roots resolved")

	initLocalTimezone()

	defer func() {
		if r := recover(); r != nil {
			buf := make([]byte, 64<<10)
			for {
				n := runtime.Stack(buf, true)
				if n < len(buf) {
					buf = buf[:n]
					break
				}
				buf = make([]byte, 2*len(buf))
			}
			log.Error().
				Interface("panic", r).
				Str("stack", string(buf)).
				Msg("FATAL: go-service panicked")
			if err := logFile.Sync(); err != nil {
				log.Error().
					Err(err).
					Msg("FATAL: failed to sync log file")
			}
			panic(r)
		}
	}()

	if err := redirectStderr(); err != nil {
		log.Warn().
			Err(err).
			Msg("Failed to redirect stderr to file")
	}

	log.Info().
		Str("version", Version).
		Msg("E7M Agent Service")

	// 父进程一旦退出立刻结束自己，避免 MXU/MFAA 崩溃后 go-service 残留。
	parentwatch.Start()

	pienv.Init()
	i18n.Init()

	if len(os.Args) < 2 {
		log.Fatal().Msg(usage)
	}

	runAgent(os.Args[1])
}
