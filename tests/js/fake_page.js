/** Just enough of a page for the panel. */
class Node {
  constructor(tag) {
    Object.assign(this, { tag, children: [], style: {}, listeners: {}, attributes: {}, own: '', value: '' });
  }
  set textContent(text) { this.own = text; this.children = []; }
  get textContent() { return this.own + this.children.map((child) => child.textContent).join(''); }
  append(...nodes) { for (const node of nodes) this.take(node, this.children.length); }
  take(node, index) {
    if (node.parent) node.parent.children = node.parent.children.filter((child) => child !== node);
    node.parent = this;
    this.children.splice(index, 0, node);
  }
  after(node) { this.parent.take(node, this.parent.children.indexOf(this) + 1); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  all(tag) { return this.children.flatMap((child) => [...(child.tag === tag ? [child] : []), ...child.all(tag)]); }
  querySelector(tag) { return this.all(tag)[0]; }
  focus() {}
  remove() {}
}

module.exports = { Node };
