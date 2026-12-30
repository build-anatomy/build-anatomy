project('pr-comparison-fixture', 'c', version: '1.0.0')
py = import('python').find_installation(pure: false)
py.extension_module('_core', 'module.c', install: true, subdir: 'pr_fixture')
py.install_sources('value.h', subdir: 'pr_fixture')
