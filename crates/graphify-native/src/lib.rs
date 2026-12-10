//! Rust port of graphify.extractors.resolution._collect_python_facts_raw.
//!
//! Exposed to Python as `graphify_native.collect_python_facts_raw`.
//!
//! Parses Python source with the same tree-sitter grammar the Python binding
//! uses and walks the tree once, producing the path-free, JSON-shaped records
//! that `_collect_python_facts_for_path` turns into symbol-resolution facts.

use std::collections::{HashMap, HashSet};

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use tree_sitter::{Node, Parser};

fn node_text(node: &Node, src: &[u8]) -> String {
    String::from_utf8_lossy(&src[node.start_byte()..node.end_byte()]).into_owned()
}

fn definition(node: Node) -> Option<Node> {
    if node.kind() == "decorated_definition" {
        node.child_by_field_name("definition")
    } else {
        Some(node)
    }
}

struct Body {
    name: String,
    class: Option<String>,
    start: usize,
    end: usize,
}

fn body_index(bodies: &[Body], starts: &[usize], start: usize, end: usize) -> Option<usize> {
    let i = starts.partition_point(|&s| s <= start);
    if i == 0 {
        return None;
    }
    let body = &bodies[i - 1];
    if start >= body.start && end <= body.end {
        Some(i - 1)
    } else {
        None
    }
}

fn param_names(params: Option<Node>, src: &[u8]) -> HashSet<String> {
    let mut out = HashSet::new();
    let Some(params) = params else {
        return out;
    };
    let mut cursor = params.walk();
    let children: Vec<Node> = params.children(&mut cursor).collect();
    for child in children {
        let kind = child.kind();
        if kind == "identifier" {
            out.insert(node_text(&child, src));
        } else if matches!(
            kind,
            "typed_parameter"
                | "default_parameter"
                | "typed_default_parameter"
                | "list_splat_pattern"
                | "dictionary_splat_pattern"
        ) {
            let name_node = child.child_by_field_name("name").or_else(|| {
                let mut inner = child.walk();
                let found = child
                    .children(&mut inner)
                    .find(|c| c.kind() == "identifier");
                found
            });
            if let Some(name_node) = name_node {
                out.insert(node_text(&name_node, src));
            }
        }
    }
    out
}

fn rebound_names(body: Node, src: &[u8]) -> HashSet<String> {
    let mut names = HashSet::new();
    let mut pending: Vec<Node> = Vec::new();
    {
        let mut cursor = body.walk();
        pending.extend(body.named_children(&mut cursor));
    }
    while let Some(node) = pending.pop() {
        let kind = node.kind();
        if kind == "function_definition" || kind == "class_definition" {
            if let Some(name) = node.child_by_field_name("name") {
                names.insert(node_text(&name, src));
            }
        } else if kind == "global_statement" {
            let mut cursor = node.walk();
            let items: Vec<Node> = node.named_children(&mut cursor).collect();
            for item in items {
                names.insert(node_text(&item, src));
            }
        } else if kind == "import_statement" || kind == "import_from_statement" {
            let mut cursor = node.walk();
            let items: Vec<Node> = node.children_by_field_name("name", &mut cursor).collect();
            for item in items {
                let text = match item.child_by_field_name("alias") {
                    Some(alias) => node_text(&alias, src),
                    None => node_text(&item, src),
                };
                let value = if kind == "import_statement" {
                    text.split('.').next().unwrap_or("").to_string()
                } else {
                    text
                };
                names.insert(value);
            }
        } else if kind != "lambda" {
            let mut cursor = node.walk();
            pending.extend(node.named_children(&mut cursor));
        }
    }
    names
}

struct Shadow<'a> {
    src: &'a [u8],
    scopes: HashMap<usize, (HashSet<String>, HashSet<String>)>,
}

impl<'a> Shadow<'a> {
    fn new(src: &'a [u8]) -> Self {
        Self {
            src,
            scopes: HashMap::new(),
        }
    }

    fn is_shadowed(&mut self, call: Node, name: &str) -> bool {
        let mut node = call;
        let mut nearest = true;
        while let Some(parent) = node.parent() {
            let kind = parent.kind();
            if kind == "function_definition" || kind == "class_definition" {
                if let Some(body) = parent.child_by_field_name("body") {
                    if body.id() == node.id() {
                        let is_function = kind == "function_definition";
                        if is_function || nearest {
                            let key = parent.id();
                            if !self.scopes.contains_key(&key) {
                                let params =
                                    param_names(parent.child_by_field_name("parameters"), self.src);
                                let rebound = rebound_names(body, self.src);
                                self.scopes.insert(key, (params, rebound));
                            }
                            let (params, rebound) = self.scopes.get(&key).unwrap();
                            if rebound.contains(name) {
                                return false;
                            }
                            if is_function && params.contains(name) {
                                return true;
                            }
                        }
                        nearest = false;
                    }
                }
            }
            node = parent;
        }
        false
    }
}

fn imported_names(node: Node, src: &[u8]) -> Vec<(String, String)> {
    let mut out = Vec::new();
    let mut past_import = false;
    let mut cursor = node.walk();
    let children: Vec<Node> = node.children(&mut cursor).collect();
    for child in children {
        let kind = child.kind();
        if kind == "import" {
            past_import = true;
            continue;
        }
        if !past_import {
            continue;
        }
        if kind == "dotted_name" {
            let name = node_text(&child, src);
            let local = if node.kind() == "import_statement" {
                name.split('.').next().unwrap_or("").to_string()
            } else {
                name.rsplit('.').next().unwrap_or("").to_string()
            };
            out.push((name, local));
        } else if kind == "aliased_import" {
            let name_node = match child.child_by_field_name("name") {
                Some(node) => node,
                None => continue,
            };
            let name = node_text(&name_node, src);
            let local = match child.child_by_field_name("alias") {
                Some(alias) => node_text(&alias, src),
                None => name.rsplit('.').next().unwrap_or("").to_string(),
            };
            out.push((name, local));
        }
    }
    out
}

fn import_from_module(node: Node, src: &[u8]) -> Option<(i64, String)> {
    let mut level: i64 = 0;
    let mut module_name = String::new();
    let mut cursor = node.walk();
    let children: Vec<Node> = node.children(&mut cursor).collect();
    for child in children {
        let kind = child.kind();
        if kind == "import" {
            break;
        }
        if kind == "relative_import" {
            let raw = node_text(&child, src);
            level = raw.chars().take_while(|&c| c == '.').count() as i64;
            let remainder = raw.trim_start_matches('.');
            if !remainder.is_empty() {
                module_name = remainder.to_string();
            }
            let mut inner = child.walk();
            let subs: Vec<Node> = child.children(&mut inner).collect();
            for sub in subs {
                if sub.kind() == "dotted_name" {
                    module_name = node_text(&sub, src);
                }
            }
        } else if kind == "dotted_name" {
            module_name = node_text(&child, src);
        }
    }
    if level == 0 && module_name.is_empty() {
        None
    } else {
        Some((level, module_name))
    }
}

fn import_in_function(node: Node) -> bool {
    let mut parent = node.parent();
    while let Some(p) = parent {
        let kind = p.kind();
        if kind == "module" {
            return false;
        }
        if kind == "function_definition" {
            return true;
        }
        parent = p.parent();
    }
    false
}

#[pyfunction]
fn collect_python_facts_raw(py: Python<'_>, source_text: &str) -> PyResult<Py<PyAny>> {
    let src = source_text.as_bytes();

    let mut parser = Parser::new();
    let language: tree_sitter::Language = tree_sitter_python::LANGUAGE.into();
    if parser.set_language(&language).is_err() {
        return Ok(py.None());
    }
    let tree = match parser.parse(src, None) {
        Some(tree) => tree,
        None => return Ok(py.None()),
    };
    let root = tree.root_node();

    let mut bodies: Vec<Body> = Vec::new();
    let mut starts: Vec<usize> = Vec::new();
    {
        let mut cursor = root.walk();
        let top_children: Vec<Node> = root.children(&mut cursor).collect();
        for top in top_children {
            let Some(node) = definition(top) else {
                continue;
            };
            let name_node = match node.child_by_field_name("name") {
                Some(node) => node,
                None => continue,
            };
            let body = match node.child_by_field_name("body") {
                Some(node) => node,
                None => continue,
            };
            let name = node_text(&name_node, src);
            let kind = node.kind();
            if kind == "function_definition" {
                bodies.push(Body {
                    name,
                    class: None,
                    start: body.start_byte(),
                    end: body.end_byte(),
                });
                starts.push(body.start_byte());
            } else if kind == "class_definition" {
                let mut body_cursor = body.walk();
                let members: Vec<Node> = body.children(&mut body_cursor).collect();
                for member in members {
                    let Some(method) = definition(member) else {
                        continue;
                    };
                    if method.kind() != "function_definition" {
                        continue;
                    }
                    let method_name = match method.child_by_field_name("name") {
                        Some(node) => node,
                        None => continue,
                    };
                    let method_body = match method.child_by_field_name("body") {
                        Some(node) => node,
                        None => continue,
                    };
                    bodies.push(Body {
                        name: node_text(&method_name, src),
                        class: Some(name.clone()),
                        start: method_body.start_byte(),
                        end: method_body.end_byte(),
                    });
                    starts.push(method_body.start_byte());
                }
            }
        }
    }

    let bodies_list = PyList::empty(py);
    for body in &bodies {
        let entry = PyDict::new(py);
        entry.set_item("name", &body.name)?;
        match &body.class {
            Some(class) => entry.set_item("class", class)?,
            None => entry.set_item("class", py.None())?,
        }
        entry.set_item("start", body.start)?;
        entry.set_item("end", body.end)?;
        bodies_list.append(entry)?;
    }

    let imports_list = PyList::empty(py);
    let scopes_list = PyList::empty(py);
    let uses_list = PyList::empty(py);

    let mut shadow = Shadow::new(src);
    let mut stack: Vec<Node> = vec![root];
    while let Some(node) = stack.pop() {
        let kind = node.kind();
        if kind == "import_statement" || kind == "import_from_statement" {
            let pairs = imported_names(node, src);
            let mut scope = node.parent();
            while let Some(candidate) = scope {
                let sk = candidate.kind();
                if sk == "module"
                    || sk == "function_definition"
                    || sk == "class_definition"
                    || sk == "lambda"
                {
                    break;
                }
                scope = candidate.parent();
            }
            if let Some(scope) = scope {
                if scope.kind() == "function_definition" {
                    for (_, local) in &pairs {
                        let entry = PyList::empty(py);
                        entry.append(local)?;
                        entry.append(scope.start_byte())?;
                        entry.append(scope.end_byte())?;
                        scopes_list.append(entry)?;
                    }
                }
            }
            if kind == "import_from_statement" {
                if let Some((level, module_name)) = import_from_module(node, src) {
                    let entry = PyDict::new(py);
                    entry.set_item("level", level)?;
                    entry.set_item("module", &module_name)?;
                    entry.set_item("line", node.start_position().row as i64 + 1)?;
                    let index =
                        body_index(&bodies, &starts, node.start_byte(), node.end_byte());
                    match index {
                        Some(index) => entry.set_item("body_index", index)?,
                        None => entry.set_item("body_index", py.None())?,
                    }
                    let top_level = match node.parent() {
                        Some(parent) => parent.kind() == "module",
                        None => false,
                    };
                    entry.set_item("top_level", top_level)?;
                    entry.set_item("in_function", import_in_function(node))?;
                    let pairs_list = PyList::empty(py);
                    for (imported, local) in &pairs {
                        let pair = PyList::empty(py);
                        pair.append(imported)?;
                        pair.append(local)?;
                        pairs_list.append(pair)?;
                    }
                    entry.set_item("pairs", pairs_list)?;
                    imports_list.append(entry)?;
                }
            }
        } else if kind == "call" {
            if let Some(function_node) = node.child_by_field_name("function") {
                if function_node.kind() == "identifier" {
                    let name = node_text(&function_node, src);
                    let index =
                        body_index(&bodies, &starts, node.start_byte(), node.end_byte());
                    if let Some(index) = index {
                        if !shadow.is_shadowed(node, &name) {
                            let entry = PyList::empty(py);
                            entry.append(index)?;
                            entry.append(&name)?;
                            entry.append(node.start_position().row as i64 + 1)?;
                            uses_list.append(entry)?;
                        }
                    }
                }
            }
        }

        let mut cursor = node.walk();
        let children: Vec<Node> = node.children(&mut cursor).collect();
        for child in children.into_iter().rev() {
            stack.push(child);
        }
    }

    let out = PyDict::new(py);
    out.set_item("bodies", bodies_list)?;
    out.set_item("imports", imports_list)?;
    out.set_item("local_scopes", scopes_list)?;
    out.set_item("uses", uses_list)?;
    Ok(out.into_any().unbind())
}

/// Rust port of ``graphify.extractors.engine._python_local_bound_names``.
///
/// Parses Python source once and, for EVERY ``function_definition`` node at any
/// nesting depth, precomputes the set of names it binds locally (parameters plus
/// assignment / for / walrus / ``with`` targets, skipping inner scopes) for both
/// ``comprehension_targets`` variants in a single tree walk.
///
/// Returned as ``{(start_byte, end_byte): {"t": [...], "f": [...]}}`` so the
/// Python caller can look a function up by the byte range of its own
/// ``function_definition`` node (unique within a file) and read the variant it
/// needs. Byte ranges match the Python-parsed tree because both use the same
/// tree-sitter-python grammar (0.25) over identical source bytes.

fn collect_assignment_targets(
    node: Option<Node>,
    src: &[u8],
    out: &mut HashSet<String>,
) {
    let Some(node) = node else {
        return;
    };
    match node.kind() {
        "identifier" => {
            out.insert(node_text(&node, src));
        }
        "pattern_list" | "tuple_pattern" | "list_pattern" => {
            let mut cursor = node.walk();
            let children: Vec<Node> = node.children(&mut cursor).collect();
            for c in children {
                collect_assignment_targets(Some(c), src, out);
            }
        }
        _ => {}
    }
}

/// Both ``comprehension_targets`` variants of the local-bound set for one
/// function, computed in a single DFS. Mirrors the Python walk exactly: skip
/// ``function_definition`` / ``class_definition`` / ``lambda`` (inner scope),
/// collect ``assignment`` / ``for_statement`` / ``for_in_clause`` (true only) /
/// ``with`` / walrus targets, and descend every non-skipped child.
fn local_bound_names_both(node: Node, src: &[u8]) -> (HashSet<String>, HashSet<String>) {
    let mut with_comp: HashSet<String> = HashSet::new();
    let mut without_comp: HashSet<String> = HashSet::new();

    let params = node.child_by_field_name("parameters");
    let param_set = param_names(params, src);
    with_comp.extend(param_set.iter().cloned());
    without_comp.extend(param_set);

    let mut stack: Vec<Node> = Vec::new();
    if let Some(body) = node.child_by_field_name("body") {
        stack.push(body);
    }
    while let Some(n) = stack.pop() {
        let mut cursor = n.walk();
        let children: Vec<Node> = n.children(&mut cursor).collect();
        for child in children {
            let kind = child.kind();
            if kind == "function_definition"
                || kind == "class_definition"
                || kind == "lambda"
            {
                continue; // inner scope — its bindings are not this function's locals
            }
            match kind {
                "assignment" => {
                    let left = child.child_by_field_name("left");
                    collect_assignment_targets(left, src, &mut with_comp);
                    collect_assignment_targets(left, src, &mut without_comp);
                }
                "for_statement" => {
                    let left = child.child_by_field_name("left");
                    collect_assignment_targets(left, src, &mut with_comp);
                    collect_assignment_targets(left, src, &mut without_comp);
                }
                // Comprehension ``for`` targets bind in the comprehension's own
                // scope, so only the comprehension_targets=True variant records
                // them (a function nested inside does not see them, #5658).
                "for_in_clause" => {
                    collect_assignment_targets(
                        child.child_by_field_name("left"),
                        src,
                        &mut with_comp,
                    );
                }
                "with_statement" => {
                    let mut wc = child.walk();
                    let clauses: Vec<Node> = child.children(&mut wc).collect();
                    for clause in clauses {
                        if clause.kind() != "with_clause" {
                            continue;
                        }
                        let mut ic = clause.walk();
                        let items: Vec<Node> = clause.children(&mut ic).collect();
                        for item in items {
                            if item.kind() != "with_item" {
                                continue;
                            }
                            let alias = item.child_by_field_name("alias");
                            collect_assignment_targets(alias, src, &mut with_comp);
                            collect_assignment_targets(alias, src, &mut without_comp);
                        }
                    }
                }
                "named_expression" => {
                    let name = child.child_by_field_name("name");
                    collect_assignment_targets(name, src, &mut with_comp);
                    collect_assignment_targets(name, src, &mut without_comp);
                }
                _ => {}
            }
            stack.push(child);
        }
    }

    (with_comp, without_comp)
}

fn collect_all_function_defs<'a>(root: Node<'a>, out: &mut Vec<Node<'a>>) {
    let mut stack: Vec<Node> = vec![root];
    while let Some(n) = stack.pop() {
        if n.kind() == "function_definition" {
            out.push(n);
        }
        let mut cursor = n.walk();
        let children: Vec<Node> = n.children(&mut cursor).collect();
        for c in children.into_iter().rev() {
            stack.push(c);
        }
    }
}

#[pyfunction]
fn python_local_bound_names_raw(py: Python<'_>, source_text: &str) -> PyResult<Py<PyAny>> {
    let src = source_text.as_bytes();

    let mut parser = Parser::new();
    let language: tree_sitter::Language = tree_sitter_python::LANGUAGE.into();
    if parser.set_language(&language).is_err() {
        return Ok(py.None());
    }
    let tree = match parser.parse(src, None) {
        Some(tree) => tree,
        None => return Ok(py.None()),
    };
    let root = tree.root_node();

    let mut funcs: Vec<Node> = Vec::new();
    collect_all_function_defs(root, &mut funcs);

    let out = PyDict::new(py);
    for func in funcs {
        let (with_comp, without_comp) = local_bound_names_both(func, src);
        let entry = PyDict::new(py);
        let t_list = PyList::empty(py);
        for name in &with_comp {
            t_list.append(name.as_str())?;
        }
        let f_list = PyList::empty(py);
        for name in &without_comp {
            f_list.append(name.as_str())?;
        }
        entry.set_item("t", t_list)?;
        entry.set_item("f", f_list)?;
        let key = (func.start_byte(), func.end_byte());
        out.set_item(key, entry)?;
    }
    Ok(out.into_any().unbind())
}

#[pymodule]
fn graphify_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(collect_python_facts_raw, m)?)?;
    m.add_function(wrap_pyfunction!(python_local_bound_names_raw, m)?)?;
    Ok(())
}
