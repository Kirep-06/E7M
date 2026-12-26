#pragma once

#include <MaaFramework/MaaDef.h>

namespace shopgrid
{

// 在 And 中把完整商品名的命中框作为 roi，返回该格居中的可见内容区，供后续识别引用。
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

} // namespace shopgrid
