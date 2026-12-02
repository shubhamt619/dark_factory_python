import argparse

from todo.core import TodoList

# ANSI color codes
GREEN = "\033[32m"
RED = "\033[31m"
RESET = "\033[0m"


def _colorize_item(item):
    """Format a todo item with appropriate ANSI colors.

    - Green for completed items ([x])
    - Red for high-priority items (priority=True)
    - Default (no color) for pending, non-priority items
    """
    mark = "x" if item["done"] else " "
    text = f"[{mark}] {item['id']}. {item['text']}"

    if item.get("priority", False):
        return f"{RED}{text}{RESET}"
    elif item["done"]:
        return f"{GREEN}{text}{RESET}"
    else:
        return text


def main(argv=None):
    parser = argparse.ArgumentParser(prog="todo")
    parser.add_argument("--file", default="todos.json")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("text")
    done = sub.add_parser("done")
    done.add_argument("id", type=int)
    undo = sub.add_parser("undo")
    undo.add_argument("id", type=int)
    delete = sub.add_parser("delete")
    delete.add_argument("id", type=int)
    priority = sub.add_parser("priority")
    priority.add_argument("id", type=int)
    list_parser = sub.add_parser("list")
    list_parser.add_argument("--pending", action="store_true")
    list_parser.add_argument("--done", action="store_true")
    list_parser.add_argument("--priority", action="store_true")
    list_parser.add_argument("--sort", choices=["priority", "status"])
    search_parser = sub.add_parser("search")
    search_parser.add_argument("query")
    update = sub.add_parser("update")
    update.add_argument("id", type=int)
    update.add_argument("status")
    edit = sub.add_parser("edit")
    edit.add_argument("id", type=int)
    edit.add_argument("text")
    sub.add_parser("clear")
    args = parser.parse_args(argv)

    todos = TodoList(args.file)
    if args.cmd == "add":
        try:
            print(f"Added #{todos.add(args.text)['id']}")
        except ValueError:
            print("Error: Duplicate item")
            return 1
    elif args.cmd == "done":
        try:
            todos.complete(args.id)
        except KeyError:
            print(f"No item #{args.id}")
            return 1
        print(f"Completed #{args.id}")
    elif args.cmd == "undo":
        try:
            todos.uncomplete(args.id)
        except KeyError:
            print(f"No item #{args.id}")
            return 1
        print(f"Uncompleted #{args.id}")
    elif args.cmd == "delete":
        try:
            todos.delete(args.id)
        except KeyError:
            print(f"No item #{args.id}")
            return 1
        print(f"Deleted #{args.id}")
    elif args.cmd == "search":
        matches = todos.search(args.query)
        if not matches:
            print("No matches")
            return 1
        for item in matches:
            print(_colorize_item(item))
        return 0
    elif args.cmd == "update":
        try:
            status = args.status
            # Normalize status to title case for storage
            normalized_status = status.title()
            todos.update_status(args.id, normalized_status)
        except ValueError as e:
            print(str(e))
            return 1
        except KeyError:
            print(f"No item #{args.id}")
            return 1
        print(f"Updated #{args.id} to {status.title()}")
    elif args.cmd == "edit":
        try:
            todos.edit(args.id, args.text)
        except KeyError:
            print(f"No item #{args.id}")
            return 1
        print(f"Edited #{args.id}")
    elif args.cmd == "priority":
        try:
            todos.set_priority(args.id)
        except KeyError:
            print(f"No item #{args.id}")
            return 1
        print(f"Prioritized #{args.id}")
    elif args.cmd == "clear":
        count = todos.clear()
        if count == 0:
            print("No items to clear")
        else:
            print(f"Cleared #{count} items")
    else:
        items = todos.list()
        if getattr(args, 'pending', False):
            items = [i for i in items if not i["done"]]
        elif getattr(args, 'done', False):
            items = [i for i in items if i["done"]]
        elif getattr(args, 'priority', False):
            items = [i for i in items if i.get("priority", False)]
        if getattr(args, 'sort', None) == "priority":
            items = sorted(items, key=lambda i: (not i.get("priority", False), i["id"]))
        elif getattr(args, 'sort', None) == "status":
            items = sorted(items, key=lambda i: (i.get("status") != "Completed", i["id"]))
        for item in items:
            print(_colorize_item(item))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
