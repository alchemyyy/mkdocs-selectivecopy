from setuptools import setup

setup(
    name='mkdocs-plugin-selectivecopy',
    version='0.1',
    description='MkDocs plugin to only copy asset files that are referenced in the markdown',
    packages=['plugin_selectivecopy'],
    include_package_data=True,
    entry_points={
        'mkdocs.plugins': [
            'selectivecopy = plugin_selectivecopy.plugin:SelectiveCopyPlugin',
        ],
    },
    install_requires=[
        'mkdocs>=1.0',
    ],
)
