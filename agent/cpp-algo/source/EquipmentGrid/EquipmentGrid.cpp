#include "EquipmentGrid.h"

#include <array>
#include <cmath>
#include <exception>
#include <utility>
#include <vector>

#include <meojson/json.hpp>

#include <MaaUtils/Logger.h>
#include <MaaUtils/NoWarningCV.hpp>

#include "RecoGrid/GridRecognizer.h"
#include "utils.h"

namespace equipmentgrid
{
namespace
{
// 第七史诗(42) 82s 和 132.5s 的详细模式。横向固定，纵向可能从残行开始。
constexpr int kColumns = 4;
constexpr int kFirstLeft = 144;
constexpr int kPitchX = 171;
constexpr int kPitchY = 129;
constexpr int kFirstTop = 145;
constexpr int kWidth = 165;
constexpr int kHeight = 111;
constexpr int kFrameMargin = 5;
// 卡片上沿为亮线紧接暗带，底沿较弱，允许右下角两张卡片底沿被背景淡化。
constexpr int kMinTopContrast = 25;
constexpr int kMaxDarkBand = 28;
constexpr int kMinBottomContrast = 10;
constexpr int kRowTolerance = 2;
// 同段完整卡片均值最低 32，超过灰度 70 的占比至少 10%。只作占位复核。
constexpr double kMinMean = 28;
constexpr double kMinBrightRatio = 0.08;
// 选中框上下边均跨过属性区，亮度超过 190。未选中时只有图标边框。
constexpr int kHighlight = 170;
// 82s、132.5~181s 同件图标与套装相关度均在 0.89 以上，126.25s 旧详情均低于 0.53。
constexpr double kIconMatch = 0.86;
constexpr int kIconPadding = 2;
// 格内主属性和副属性使用不同字号，按右侧详情字宽换算，允许亚像素排版偏移。
constexpr double kMainScale = 1.15;
constexpr double kNumberScale = 1.2;
constexpr int kWidthTolerance = 4;
constexpr int kGridText = 125;
constexpr int kDimGridText = 86;
constexpr int kPanelText = 120;
// 132.5s 点击光效在空行残留 11 个亮点，单个数字仍有 32 个亮点。
constexpr int kMinGlyphPixels = 20;
constexpr double kNumberMatch = 0.75; // 正例最低 0.78，错位反例最高 0.31。
constexpr int kStatsFloor = 80;       // 削弱格间背景差异，保留主副词条笔画。

using Projection = std::array<cv::Mat, kColumns>;

double edge_score(const Projection& bands, int y)
{
    double sum = 0;
    int bottom_edges = 0;
    for (const auto& band : bands) {
        const auto* v = band.ptr<float>();
        const double top = (v[y] + v[y + 1] - v[y + 2] - v[y + 3]) / 2;
        if (top < kMinTopContrast || v[y + 2] > kMaxDarkBand || v[y + 3] > kMaxDarkBand) {
            return 0;
        }
        sum += top;
        const double bottom = (v[y + 109] + v[y + 110] + v[y + 111]) / 3 - (v[y + 107] + v[y + 108]) / 2;
        if (bottom >= kMinBottomContrast) {
            ++bottom_edges;
        }
    }
    return bottom_edges >= 2 ? sum : 0;
}

recogrid::GridLayout detect_layout(const cv::Mat& image, const cv::Mat& gray)
{
    recogrid::GridLayout layout;
    layout.roi = image;
    Projection bands;
    for (int col = 0; col < kColumns; ++col) {
        const int x = kFirstLeft + col * kPitchX;
        layout.cols.push_back({ x, x + kWidth });
        // 投影只取图标中段，避开左上角锁、新装备角标和右上角强化档位。
        cv::reduce(gray.colRange(x + 26, x + 57), bands[col], 1, cv::REDUCE_AVG, CV_32F);
    }
    const int last_top = image.rows - kHeight - kFrameMargin;
    const auto is_row = [&](int y) {
        const double score = edge_score(bands, y);
        return score > 0 && edge_score(bands, y + 1) <= score;
    };
    // 滚动后残行底边也会命中（y=204），真正的完整行从 223、352、480 开始。
    // 在原首行范围内比较连续完整行数，同长时仍取最靠上的一组，不跨过缺行。
    for (int first = kFirstTop; first <= kFirstTop + kPitchY + kRowTolerance && first <= last_top; ++first) {
        if (!is_row(first)) {
            continue;
        }
        std::vector<recogrid::Segment> rows { { first, first + kHeight } };
        int y = first + kPitchY - kRowTolerance;
        while (y <= last_top && y <= rows.back().start + kPitchY + kRowTolerance) {
            if (!is_row(y)) {
                ++y;
                continue;
            }
            rows.push_back({ y, y + kHeight });
            y += kPitchY - kRowTolerance;
        }
        if (rows.size() > layout.rows.size()) {
            layout.rows = std::move(rows);
        }
    }
    for (const auto& row : layout.rows) {
        for (const auto& col : layout.cols) {
            layout.cells.emplace_back(col.start, row.start, kWidth, kHeight);
        }
    }
    return layout;
}

bool highlighted(const cv::Mat& gray, const cv::Rect& rect)
{
    const auto stripe = gray.colRange(rect.x + 20, rect.x + 149);
    return cv::mean(stripe.row(rect.y - 3))[0] >= kHighlight && cv::mean(stripe.row(rect.y + 114))[0] >= kHighlight;
}

double correlation(const cv::Mat& image, const cv::Mat& pattern)
{
    cv::Mat result;
    cv::matchTemplate(image, pattern, result, cv::TM_CCOEFF_NORMED);
    double peak = 0;
    cv::minMaxLoc(result, nullptr, &peak);
    return peak;
}

bool matches_icon(const cv::Mat& image, const cv::Rect& rect)
{
    const cv::Point card(rect.x + 8, rect.y + 5);
    const cv::Point panel(885, 177);
    const cv::Size padding(kIconPadding, kIconPadding);
    for (const auto& part : { cv::Rect(10, 10, 59, 60), cv::Rect(57, 47, 25, 30) }) {
        auto search = part + panel - cv::Point(kIconPadding, kIconPadding);
        search += padding + padding;
        if (correlation(image(search), image(part + card)) < kIconMatch) {
            return false;
        }
    }
    return true;
}

bool matches_number(const cv::Mat& small, const cv::Mat& large, double scale, int threshold)
{
    const auto digits = cv::boundingRect(large > kPanelText);
    const auto source = cv::boundingRect(small > threshold);
    if (source.empty() || digits.empty() || std::abs(source.width * scale - digits.width) > kWidthTolerance) {
        return false;
    }
    cv::Mat enlarged;
    cv::resize(small, enlarged, {}, scale, kNumberScale);
    // 面板数值右对齐，卡片数值左对齐。校验整串宽度后再容许字形小范围平移。
    const auto pattern = large(cv::Rect(digits.x, 1, digits.width, large.rows - 2));
    return enlarged.cols >= pattern.cols && enlarged.rows >= pattern.rows && correlation(enlarged, pattern) >= kNumberMatch;
}

bool matches_values(const cv::Mat& gray, const cv::Rect& rect)
{
    const auto card = gray(rect);
    constexpr std::array kCardRows { 16, 38, 59, 80, 101 };
    constexpr std::array kPanelRows { 341, 382, 404, 426, 448 };
    bool ended = false;
    for (size_t i = 0; i < kCardRows.size(); ++i) {
        const auto small = card(cv::Rect(119, kCardRows[i] - 9, 43, 19));
        const auto large = gray(cv::Rect(1150, kPanelRows[i] - 10, 71, 21));
        // 稀有装备有两条副属性。此后要求两边同时为空或都有可比数值，不允许跳行。
        if (i >= 3 && cv::countNonZero(large > kPanelText) == 0 && cv::countNonZero(small > kDimGridText) < kMinGlyphPixels) {
            ended = true;
            continue;
        }
        if (ended || !matches_number(small, large, i == 0 ? kMainScale : kNumberScale, i == 0 ? kGridText : kDimGridText)) {
            return false;
        }
    }
    return matches_number(card(cv::Rect(23, 84, 45, 23)), gray(cv::Rect(1150, 472, 71, 21)), kNumberScale, kGridText);
}

std::vector<int> sample(const cv::Mat& region, cv::Size size)
{
    cv::Mat tile;
    cv::resize(region, tile, size, 0, 0, cv::INTER_AREA);
    return { tile.begin<unsigned char>(), tile.end<unsigned char>() };
}
} // namespace

MaaBool MAA_CALL Recognize(
    MaaContext*,
    MaaTaskId,
    const char*,
    const char*,
    const char*,
    const MaaImageBuffer* image,
    const MaaRect*,
    void*,
    MaaRect* out_box,
    MaaStringBuffer* out_detail)
{
    if (!image || !out_box || !out_detail) {
        return false;
    }
    try {
        const auto frame = to_mat(image);
        if (frame.size() != cv::Size(1280, 720) || frame.type() != CV_8UC3) {
            return false;
        }
        cv::Mat gray;
        cv::cvtColor(frame, gray, cv::COLOR_BGR2GRAY);
        const auto layout = detect_layout(frame, gray);
        recogrid::GridRecognitionOptions options;
        options.region_.roi_ = { 0, 0, frame.cols, frame.rows };
        options.min_occupied_mean = kMinMean;
        options.min_occupied_bright_ratio = kMinBrightRatio;
        const auto grid = recogrid::RecognizeGrid(frame, options, layout);
        if (grid.empty()) {
            return false;
        }

        // 库存计数不能证明筛选后的总件数。每帧只报告可见完整行，不把原位置当作物品身份。
        json::array cells;
        int selected = -1;
        bool matched = false;
        for (const auto& cell : grid.cells) {
            if (!cell.occupied) {
                return false;
            }
            const auto& rect = cell.screen_rect;
            if (highlighted(gray, rect)) {
                if (selected >= 0) {
                    return false;
                }
                selected = static_cast<int>(cell.index);
                matched = matches_icon(frame, rect) && matches_values(gray, rect);
            }
            const auto card = gray(rect);
            const auto icon = sample(card(cv::Rect(18, 5, 72, 77)), { 12, 12 });
            const auto stats = sample(card(cv::Rect(95, 4, 56, 94)) - kStatsFloor, { 12, 20 });
            cells.emplace_back(
                json::object {
                    { "box", json::array { rect.x, rect.y, rect.width, rect.height } },
                    { "icon", icon },
                    { "stats", stats },
                });
        }
        const json::value detail = json::object { { "cells", std::move(cells) }, { "selected", selected }, { "matched", matched } };
        *out_box = { kFirstLeft,
                     layout.rows.front().start,
                     layout.cols.back().end - kFirstLeft,
                     layout.rows.back().end - layout.rows.front().start };
        return MaaStringBufferSet(out_detail, detail.dumps().c_str());
    }
    catch (const std::exception& error) {
        LogError << "Equipment grid recognition failed" << error.what();
        return false;
    }
}

} // namespace equipmentgrid
