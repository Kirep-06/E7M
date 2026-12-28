#pragma once

#include <MaaFramework/MaaDef.h>

namespace equipmentgrid
{
// Returns a fresh visible grid. A detected grid need not have a synchronized detail panel.
MaaBool MAA_CALL Recognize(
    MaaContext* context,
    MaaTaskId task_id,
    const char* node_name,
    const char* custom_recognition_name,
    const char* custom_recognition_param,
    const MaaImageBuffer* image,
    const MaaRect* roi,
    void* trans_arg,
    MaaRect* out_box,
    MaaStringBuffer* out_detail);
} // namespace equipmentgrid
