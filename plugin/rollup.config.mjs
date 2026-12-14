import commonjs from "@rollup/plugin-commonjs";
import nodeResolve from "@rollup/plugin-node-resolve";
import terser from "@rollup/plugin-terser";
import typescript from "@rollup/plugin-typescript";
import path from "node:path";
import url from "node:url";

const isWatching = !!process.env.ROLLUP_WATCH;
const sdPlugin = "com.scriptdeck.runner.sdPlugin";

function makeConfig(input, outFile, emitPackageJson) {
	return {
		input,
		output: {
			file: outFile,
			format: "es",
			sourcemap: isWatching,
			sourcemapPathTransform: (relativeSourcePath, sourcemapPath) => {
				return url.pathToFileURL(path.resolve(path.dirname(sourcemapPath), relativeSourcePath)).href;
			},
		},
		plugins: [
			{
				name: "watch-externals",
				buildStart() {
					this.addWatchFile(`${sdPlugin}/manifest.json`);
				},
			},
			typescript({
				mapRoot: isWatching ? "./" : undefined,
			}),
			nodeResolve({
				browser: false,
				exportConditions: ["node"],
				preferBuiltins: true,
			}),
			commonjs(),
			!isWatching && terser(),
			...(emitPackageJson
				? [
						{
							name: "emit-module-package-file",
							generateBundle() {
								this.emitFile({
									fileName: "package.json",
									source: `{ "type": "module" }`,
									type: "asset",
								});
							},
						},
					]
				: []),
		],
	};
}

export default [
	makeConfig("src/plugin.ts", `${sdPlugin}/bin/plugin.js`, true),
	makeConfig("src/standalone.ts", "dist/standalone.js", false),
];
