import {test} from "node:test";
import assert from "node:assert/strict";
import {audit, merge} from "./timing.mjs";

test("apply channel and controller overrides before checking inherited delays", () => {
    const {nodes, defaults} = merge([
        {defaults: {pre_delay: 200, post_delay: 200, rate_limit: 1000}, files: [{OpenGame: {next: ["Page"]}}]},
        {files: [{OpenGame: {pre_delay: 0}}]},
        {files: [{OpenGame: {post_delay: 0}}]},
    ]);
    assert.deepEqual(audit("OpenGame", nodes.get("OpenGame"), defaults).errors, []);
    assert.equal(audit("OpenGame", {}, defaults).errors.length, 1);
    assert.equal(audit("OpenGame", nodes.get("OpenGame"), defaults).warnings.length, 1);
});

test("freeze interval is independent of node polling", () => {
    for (const field of ["pre_wait_freezes", "post_wait_freezes", "repeat_wait_freezes"]) {
        const check = wait => audit("Slide", {rate_limit: 100, [field]: wait}, {});
        for (const bad of [200, {time: 200}, {time: 200, rate_limit: 0}, {time: 200, rate_limit: 100, timeout: 150}]) {
            assert.ok(check(bad).errors.length);
        }
        assert.deepEqual(check({time: 200, rate_limit: 100}), {errors: [], warnings: []});
        assert.equal(check({time: 200, rate_limit: 500}).warnings.length, 1);
    }
});

test("warn on busy self loops and reject unannotated long waits", () => {
    assert.equal(audit("Scan", {next: ["[JumpBack]Scan"], rate_limit: 0}, {}).warnings.length, 1);
    assert.deepEqual(audit("Scan", {next: ["Ready"], rate_limit: 0}, {}).warnings, []);
    assert.equal(audit("Scan", {post_delay: 3000}, {}).errors.length, 1);
    assert.deepEqual(audit("Scan", {post_delay: 3000, desc: "等待开场动画"}, {}).errors, []);
});
