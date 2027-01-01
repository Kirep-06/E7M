// 双端 CI 只检查测试入口。本地显式开关才修改开发工作区的接口。
import {readFileSync, writeFileSync} from "node:fs";
import {pathToFileURL} from "node:url";

export const sceneTestImport = "tasks/SceneNavigationTest.json";

export function checkSceneTests(data) {
    const testFiles = [sceneTestImport, "tasks/SceneHomeTest.json"];
    const testNames = ["SceneHomeTest", "SceneMailboxTest", "SceneSecretShopTest"];
    if (data.import.some((file) => testFiles.includes(file)) || data.task?.some(({name}) => testNames.includes(name))) {
        throw new Error("打包前请关闭公共场景测试入口");
    }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    const mode = process.argv[2];
    if (process.argv.length !== 3 || !["--ci", "--enable", "--disable"].includes(mode)) {
        throw new Error("请选择 --ci、--enable 或 --disable");
    }
    const path = new URL("../../assets/interface.json", import.meta.url);
    const data = JSON.parse(readFileSync(path, "utf8"));
    if (mode === "--ci") {
        checkSceneTests(data);
        console.log("公共场景测试入口已关闭");
        process.exit(0);
    }
    const enabled = data.import.includes(sceneTestImport);
    const requested = mode === "--enable";
    if (enabled !== requested) {
        if (requested) data.import.push(sceneTestImport);
        else data.import = data.import.filter((file) => file !== sceneTestImport);
        writeFileSync(path, JSON.stringify(data, null, 4) + "\n");
    }
    console.log(requested ? "已开启邮箱和秘密商店导航测试" : "已关闭导航测试");
}
