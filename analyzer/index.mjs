// This program reads TypeScript as data. It never imports or runs the target code.
import fs from 'node:fs';
import path from 'node:path';
import { Project, Node } from 'ts-morph';

function analyze(directory) {
  const root = fs.realpathSync(directory);
  if (!fs.statSync(root).isDirectory()) throw new Error('Input must be a directory.');
  const project = new Project({
    skipAddingFilesFromTsConfig: true,
    skipFileDependencyResolution: true,
    compilerOptions: { noLib: true },
  });
  const ignored = new Set(['node_modules', 'dist', 'build', '.git']);
  function visit(dir) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const filename = path.join(dir, entry.name);
      if (entry.isSymbolicLink()) continue;
      if (entry.isDirectory() && !ignored.has(entry.name)) visit(filename);
      if (entry.isFile() && entry.name.endsWith('.ts') && !entry.name.endsWith('.d.ts')) {
        project.addSourceFileAtPath(filename);
      }
    }
  }
  visit(root);
  const relative = filename => path.relative(root, filename).split(path.sep).join('/');
  const sources = project.getSourceFiles().sort((a, b) => a.getFilePath().localeCompare(b.getFilePath()));
  const indexed = new Set(sources.map(source => source.getFilePath()));
  const files = sources.map(source => {
    const functions = source.getFunctions().map(fn => ({
      name: fn.getName() ?? '<anonymous>', kind: 'function',
      start_line: fn.getStartLineNumber(), end_line: fn.getEndLineNumber(),
    }));
    for (const statement of source.getVariableStatements()) {
      for (const declaration of statement.getDeclarations()) {
        const init = declaration.getInitializer();
        if (init && (Node.isArrowFunction(init) || Node.isFunctionExpression(init))) {
          functions.push({ name: declaration.getName(), kind: 'function_variable',
            start_line: declaration.getStartLineNumber(), end_line: declaration.getEndLineNumber() });
        }
      }
    }
    functions.sort((a, b) => a.start_line - b.start_line);
    const imports = source.getImportDeclarations().map(declaration => {
      const target = declaration.getModuleSpecifierSourceFile();
      return {
        specifier: declaration.getModuleSpecifierValue(),
        line: declaration.getStartLineNumber(),
        target: target && indexed.has(target.getFilePath()) ? relative(target.getFilePath()) : null,
      };
    });
    return { path: relative(source.getFilePath()), functions, imports };
  });
  const edges = files.flatMap(file => file.imports.filter(item => item.target !== null).map(item => ({
    source: file.path, target: item.target, kind: 'imports', line: item.line,
  })));
  return { schema_version: 1, files, edges };
}

try {
  if (process.argv.length !== 3) throw new Error('Usage: node index.mjs <directory>');
  process.stdout.write(JSON.stringify(analyze(process.argv[2])) + '\n');
} catch (error) {
  process.stderr.write(`Analyzer error: ${error.message}\n`);
  process.exitCode = 1;
}
