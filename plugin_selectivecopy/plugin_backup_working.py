import os
import shutil
import logging
from urllib.parse import urlparse, unquote
from bs4 import BeautifulSoup

from mkdocs.plugins import BasePlugin
from mkdocs.structure.files import Files

# Set up a logger for this plugin
log = logging.getLogger("mkdocs.plugins.SelectiveCopyPlugin")
log.setLevel(logging.INFO)

class SelectiveCopyPlugin(BasePlugin):

	def __init__(self):
		"""
		Initialize the plugin.
		
		self.media_files will store the File objects for all media.
		self_media_map will be a lookup dictionary mapping
		destination paths to File objects.
		"""
		self.media_files = []
		self.media_map = {}
		log.info("SelectiveCopyPlugin initialized.")

	def on_files(self, files: Files, config):
		"""
		Hook into the on_files event.
		
		This event runs before the build. We iterate through all files
		MkDocs has found. We "steal" the media files by removing them
		from the files collection and storing them in self.media_files.
		
		This prevents MkDocs from copying them in the 'Copying media file' step.
		"""
		new_files_collection = []
		
		for file in files:
			if file.is_media_file():
				# This is a media file. Store it for later.
				self.media_files.append(file)
				log.debug(f"Intercepted media file: {file.src_path}")
			else:
				# This is a documentation page or a theme asset. Keep it.
				new_files_collection.append(file)
				
		# Create a quick-lookup map.
		# We normalize to forward slashes for cross-platform consistency.
		self.media_map = {
			file.dest_path.replace('\\', '/'): file 
			for file in self.media_files
		}
		
		log.info(f"Intercepted {len(self.media_files)} media files. Allowing {len(new_files_collection)} files to proceed.")
		
		# Return the new collection, which no longer contains any media files.
		return Files(new_files_collection)

	def on_post_build(self, config):
		"""
		Hook into the on_post_build event.
		
		This event runs after all HTML is generated. We will now
		scan the built HTML files, find all links, and copy the
		required media files from our 'stolen' list.
		"""
		site_dir = config['site_dir']
		required_paths = set()

		log.info("Build complete. Scanning HTML files for required media...")

		# Walk through the entire 'site' directory
		for root, _, filenames in os.walk(site_dir):
			for filename in filenames:
				if not filename.endswith('.html'):
					continue
				
				html_file_path = os.path.join(root, filename)

				# Get the relative path to check against our media map
				relative_dest_path = os.path.relpath(
					html_file_path, site_dir
				)
				normalized_path = relative_dest_path.replace('\\', '/')

				# If this HTML file is in our media map, it's an asset,
				# not a page to be scanned. So, we skip it.
				if normalized_path in self.media_map:
					log.debug(f"Skipping scan of HTML media file: {normalized_path}")
					continue

				html_dir = os.path.dirname(html_file_path)
				
				try:
					with open(html_file_path, 'r', encoding='utf-8') as f:
						soup = BeautifulSoup(f.read(), 'html.parser')
					
					# Find all tags with 'src' or 'href'
					tags = soup.find_all(src=True) + soup.find_all(href=True)
					
					for tag in tags:
						link = tag.get('src') or tag.get('href')
						
						# Clean up the link
						if not link:
							continue
						
						# Ignore external links, anchors, mailto, etc.
						if link.startswith(('#', 'mailto:', 'http:', 'https:', '//')):
							continue
							
						# Decode URL-encoded characters (e.g., %20 -> space)
						# and remove query params/fragments
						clean_link = unquote(urlparse(link).path)
						
						# Resolve the link's path relative to the HTML file
						# to get its absolute destination path
						abs_dest_path = os.path.normpath(
							os.path.join(html_dir, clean_link)
						)
						
						# Check if this path is inside the site_dir
						if not abs_dest_path.startswith(site_dir):
							# This link points outside the site (e.g., ../../other)
							continue
							
						# Get the path relative to the site_dir
						relative_dest_path = os.path.relpath(
							abs_dest_path, site_dir
						)
						
						# Normalize to forward slashes
						relative_dest_path = relative_dest_path.replace('\\', '/')
						
						# Add this to our set of required files
						required_paths.add(relative_dest_path)

				except Exception as e:
					log.warning(f"Error parsing HTML file {html_file_path}: {e}")

		# Now, copy only the files that are in both
		# self.media_map AND required_paths
		
		copied_count = 0
		log.info(f"Scan complete. Found {len(required_paths)} unique linked resources.")
		
		for rel_path in required_paths:
			if rel_path in self.media_map:
				# This is a media file we intercepted! Let's copy it.
				file_to_copy = self.media_map[rel_path]
				
				src = file_to_copy.abs_src_path
				dest = file_to_copy.abs_dest_path
				
				try:
					log.info(f"Copying required file: {file_to_copy.src_path}")
					
					# --- START: Python 2/3 Compatibility Fix ---
					# The 'exist_OK' argument is not available in Python 2.
					# We must manually check if the directory exists first.
					dest_dir = os.path.dirname(dest)
					if not os.path.exists(dest_dir):
						os.makedirs(dest_dir)
					# --- END: Python 2/3 Compatibility Fix ---
						
					shutil.copy(src, dest)
					copied_count += 1
				except Exception as e:
					# Log the full error, including the exception type
					log.error(f"Failed to copy {src} to {dest}: {type(e).__name__} - {e}")

		total_intercepted = len(self.media_files)
		log.info(f"--- Selective Copy Report ---")
		log.info(f"Total media files found:   {total_intercepted}")
		log.info(f"Media files copied:		{copied_count}")
		log.info(f"Media files skipped:	   {total_intercepted - copied_count}")
		log.info(f"-------------------------------")