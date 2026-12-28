// Package equipmentenhance reads and scores equipment for the enhancement pipeline.
package equipmentenhance

import (
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/taskersink/userlog"
)

// Register binds the equipment recognizers to the pipeline.
func Register() {
	maaregister.Recognition("EquipmentPanel", &reader{})
	maaregister.Recognition("EquipmentBagReady", &reader{})
	maaregister.Recognition("EquipmentPreview", &reader{})
	userlog.RegisterEntry("EquipmentEnhanceStart", func() userlog.Reporter { return &report{} }, nil)
	maaregister.Recognition("EquipmentStartItem", &check{})
	maaregister.Recognition("EquipmentEvaluate", &check{})
	maaregister.Recognition("EquipmentAuto", &check{})
	maaregister.Recognition("EquipmentTier", &check{})
	maaregister.Recognition("EquipmentSubmit", &check{})
	maaregister.Recognition("EquipmentClosePowderRefund", &check{})
	maaregister.Recognition("EquipmentSale", &check{})
	maaregister.Recognition("EquipmentConfirm", &check{})
	maaregister.Recognition("EquipmentBack", &check{})
	maaregister.Recognition("EquipmentReturned", &check{})
	maaregister.Recognition("EquipmentSelect", &check{})
	maaregister.Recognition("EquipmentLost", &check{})
	maaregister.Recognition("EquipmentDone", &check{})
}
