extends SceneTree
# Loads the files after "--". Godot reads a broken script again only when it changed,
# so a second import says nothing about it; loading always does.

func _initialize():
	for path in OS.get_cmdline_user_args():
		load(path)
	quit()
