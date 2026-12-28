package main

import (
	"e7m/agent/go-service/arena"
	"e7m/agent/go-service/common/attachregex"
	"e7m/agent/go-service/common/autoalt"
	"e7m/agent/go-service/common/clearhitcount"
	"e7m/agent/go-service/common/controllername"
	"e7m/agent/go-service/common/countdown"
	"e7m/agent/go-service/common/currency"
	"e7m/agent/go-service/common/everynthhit"
	"e7m/agent/go-service/common/expendable"
	"e7m/agent/go-service/common/expressionrecognition"
	"e7m/agent/go-service/common/failurecollector"
	"e7m/agent/go-service/common/falseaction"
	"e7m/agent/go-service/common/focusocr"
	"e7m/agent/go-service/common/listcomplete"
	"e7m/agent/go-service/common/notmatched"
	"e7m/agent/go-service/common/pipelineoverride"
	"e7m/agent/go-service/common/poststop"
	"e7m/agent/go-service/common/processrunning"
	"e7m/agent/go-service/common/repeataction"
	"e7m/agent/go-service/common/runonce"
	"e7m/agent/go-service/common/subtask"
	"e7m/agent/go-service/common/textinput"
	"e7m/agent/go-service/common/windowocclusion"
	"e7m/agent/go-service/daily"
	"e7m/agent/go-service/episode"
	"e7m/agent/go-service/equipmentenhance"
	"e7m/agent/go-service/exploration"
	"e7m/agent/go-service/forge"
	"e7m/agent/go-service/pkg/resource"
	"e7m/agent/go-service/secretshop"
	"e7m/agent/go-service/shopenergy"
	"e7m/agent/go-service/taskersink/aspectratio"
	"e7m/agent/go-service/taskersink/cursormove"
	"e7m/agent/go-service/taskersink/game"
	"e7m/agent/go-service/taskersink/taskfail"
	"e7m/agent/go-service/taskersink/userlog"
	"e7m/agent/go-service/taskersink/windowhang"
	"e7m/agent/go-service/worldboss"
	"github.com/rs/zerolog/log"
)

func registerAll() {
	// Resource Sink
	resource.EnsureResourcePathSink()

	// Pre-Check Custom
	aspectratio.Register()
	cursormove.Register()
	windowhang.Register()
	userlog.Register()
	game.Register()
	taskfail.Register()

	// General Custom
	subtask.Register()
	failurecollector.Register()
	clearhitcount.Register()
	everynthhit.Register()
	runonce.Register()
	pipelineoverride.Register()
	expressionrecognition.Register()
	notmatched.Register()
	focusocr.Register()
	listcomplete.Register()
	expendable.Register()
	attachregex.Register()
	textinput.Register()
	autoalt.Register()
	falseaction.Register()
	controllername.Register()
	windowocclusion.Register()
	repeataction.Register()
	poststop.Register()
	processrunning.Register()

	countdown.Register()
	currency.Register()
	arena.Register()
	daily.Register()
	episode.Register()
	equipmentenhance.Register()
	exploration.Register()
	forge.Register()
	secretshop.Register()
	shopenergy.Register()
	worldboss.Register()
	log.Info().
		Msg("Custom component and sink registration completed")
}
