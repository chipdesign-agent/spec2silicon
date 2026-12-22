/** 文件树只从 Draft 路径派生目录，不引入后端目录模型。 */
import { useMemo } from "react";

/** 只依赖逻辑路径：legacy 草稿与 IDE v1 清单（无正文）共用同一棵树。 */
interface TreeFile {
  path: string;
}

interface FileTreeProps {
  files: readonly TreeFile[];
  selectedIndex: number;
  onSelect: (index: number) => void;
  onAdd: () => void;
  disabled?: boolean;
  canAdd?: boolean;
}

function TreeIcon({ folder = false }: { folder?: boolean }) {
  return <svg className="file-tree-icon" aria-hidden="true" viewBox="0 0 16 16" width="15" height="15" fill="none"
    stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round">
    <path d={folder ? "M1.5 4h5l1.5 2h6.5v7H1.5z" : "M4 1.5h5l3.5 3.5v9.5H4z M9 1.5V5h3.5"} />
  </svg>;
}

interface DirectoryNode {
  name: string;
  path: string;
  children: Map<string, DirectoryNode>;
  file?: { index: number; file: TreeFile };
}

function buildTree(files: readonly TreeFile[]): DirectoryNode {
  const root: DirectoryNode = { name: "", path: "", children: new Map() };
  files.forEach((file, index) => {
    const segments = file.path.split("/").filter(Boolean);
    let node = root;
    for (const segment of segments) {
      const path = node.path ? `${node.path}/${segment}` : segment;
      let child = node.children.get(segment);
      if (!child) {
        child = { name: segment, path, children: new Map() };
        node.children.set(segment, child);
      }
      node = child;
    }
    if (segments.length > 0) node.file = { index, file };
  });
  return root;
}

function TreeDirectory({ node, selectedIndex, onSelect, disabled }: {
  node: DirectoryNode;
  selectedIndex: number;
  onSelect: (index: number) => void;
  disabled: boolean;
}) {
  const entries = Array.from(node.children.values()).sort((a, b) => {
    if (!!a.file !== !!b.file) return a.file ? 1 : -1;
    return a.name.localeCompare(b.name);
  });
  return (
    <ul className="file-tree-list">
      {entries.map((entry) => (
        <li key={entry.path}>
          {entry.file ? (
            <button
              type="button"
              className="file-tree-file"
              aria-current={entry.file.index === selectedIndex ? "true" : undefined}
              disabled={disabled}
              onClick={() => onSelect(entry.file!.index)}
            >
              <TreeIcon />{entry.name}
            </button>
          ) : (
            <details open>
              <summary><TreeIcon folder />{entry.name}</summary>
              <TreeDirectory node={entry} selectedIndex={selectedIndex} onSelect={onSelect} disabled={disabled} />
            </details>
          )}
        </li>
      ))}
    </ul>
  );
}

export function FileTree({ files, selectedIndex, onSelect, onAdd, disabled = false, canAdd = true }: FileTreeProps) {
  const tree = useMemo(() => buildTree(files), [files]);
  return (
    <section className="file-tree panel" aria-labelledby="file-tree-heading">
      <header className="file-tree-header">
        <h2 id="file-tree-heading">Files</h2>
        <button type="button" className="button button-small" onClick={onAdd} disabled={disabled || !canAdd}>Add file</button>
      </header>
      {files.length ? (
        <TreeDirectory node={tree} selectedIndex={selectedIndex} onSelect={onSelect} disabled={disabled} />
      ) : <p className="muted">No files in this draft.</p>}
    </section>
  );
}
