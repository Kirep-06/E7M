// 双端 CI 在复制资源前运行。本地仅在显式开启时修改开发工作区的接口。
import {readFileSync, writeFileSync} from "node:fs";
import {pathToFileURL} from "node:url";

export const sceneTestImport = "tasks/SceneNavigationTest.json";

export function includeSceneTests({GITHUB_REF: ref, GITHUB_BASE_REF: base}) {
    if (base) return base === "dev";
    return ref === "refs/heads/dev" || /^refs\/tags\/v\d+\.\d+\.\d+-(alpha|beta|rc)\.\d+$/.test(ref);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    const mode = process.argv[2];
    if (process.argv.length !== 3 || !["--ci", "--enable", "--disable"].includes(mode)) {
        throw new Error("请选择 --ci、--enable 或 --disable");
    }
    const path = new URL("../../assets/interface.json", import.meta.url);
    const data = JSON.parse(readFileSync(path, "utf8"));
    const enabled = data.import.includes(sceneTestImport);
    if (mode === "--ci" && enabled) throw new Error("源码不应默认加载导航测试，请关闭本地测试入口后再提交");
    const requested = mode === "--ci" ? includeSceneTests(process.env) : mode === "--enable";
    if (enabled !== requested) {
        if (requested) data.import.push(sceneTestImport);
        else data.import = data.import.filter((file) => file !== sceneTestImport);
        writeFileSync(path, JSON.stringify(data, null, 4) + "\n");
    }
    console.log(requested ? "已开启邮箱和秘密商店导航测试" : "已关闭导航测试");
}
