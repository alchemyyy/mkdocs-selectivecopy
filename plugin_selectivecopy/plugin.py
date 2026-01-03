import os
import re
import shutil
import logging
from urllib.parse import urlparse, unquote
from bs4 import BeautifulSoup

from mkdocs.plugins import BasePlugin
from mkdocs.structure.files import Files

try:
	from PIL import Image
	import piexif
	EXIF_SUPPORT = True
except ImportError:
	EXIF_SUPPORT = False

try:
	import subprocess
	VIDEO_SUPPORT = True
except ImportError:
	VIDEO_SUPPORT = False

# Set up a logger for this plugin
log = logging.getLogger("mkdocs.plugins.SelectiveCopyPlugin")
log.setLevel(logging.INFO)

class SelectiveCopyPlugin(BasePlugin):

	# Image extensions to process
	# Note: PNG and WebP use different metadata systems (PNG chunks, XMP)
	# but we'll handle them through PIL which can strip metadata on save
	IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.tiff', '.tif', '.png', '.webp', '.heic', '.heif'}
	
	# Video extensions to process
	VIDEO_EXTENSIONS = {'.mp4', '.mkv', '.avi', '.mov', '.webm', '.m4v', '.flv', '.wmv'}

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
		
		if not EXIF_SUPPORT:
			log.warning("PIL/Pillow or piexif not installed. Image metadata stripping disabled.")
			log.warning("Install with: pip install Pillow piexif")
		
		# Store video support status as instance variable
		self.video_support = VIDEO_SUPPORT
		if not self.video_support:
			log.warning("subprocess not available. Video metadata stripping disabled.")
		else:
			# Check if ffmpeg is available
			try:
				subprocess.run(['ffmpeg', '-version'], 
					stdout=subprocess.PIPE, 
					stderr=subprocess.PIPE,
					check=True)
			except (subprocess.CalledProcessError, FileNotFoundError):
				log.warning("ffmpeg not found. Video metadata stripping disabled.")
				log.warning("Install ffmpeg: https://ffmpeg.org/download.html")
				self.video_support = False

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

	def strip_video_metadata(self, video_path):
		"""
		Strip privacy-compromising metadata from video files while preserving
		the video/audio streams themselves.
		
		Uses ffmpeg to copy streams without re-encoding while stripping metadata.
		
		Args:
			video_path: Path to the video file to process
			
		Returns:
			bool: True if metadata was stripped successfully, False otherwise
		"""
		if not self.video_support:
			return False
			
		ext = os.path.splitext(video_path)[1].lower()
		if ext not in self.VIDEO_EXTENSIONS:
			return False
		
		try:
			# Create temporary output file
			temp_path = video_path + '.tmp'
			
			# Use ffmpeg to strip metadata
			# -i: input file
			# -map_metadata -1: strip all metadata
			# -c copy: copy streams without re-encoding (fast)
			# -fflags +bitexact: strip additional metadata
			cmd = [
				'ffmpeg',
				'-i', video_path,
				'-map_metadata', '-1',
				'-c', 'copy',
				'-fflags', '+bitexact',
				'-y',  # Overwrite output file if it exists
				temp_path
			]
			
			result = subprocess.run(
				cmd,
				stdout=subprocess.PIPE,
				stderr=subprocess.PIPE,
				check=False
			)
			
			if result.returncode == 0 and os.path.exists(temp_path):
				# Replace original with stripped version
				shutil.move(temp_path, video_path)
				log.debug(f"Stripped metadata from video {video_path}")
				return True
			else:
				# Clean up temp file if it exists
				if os.path.exists(temp_path):
					os.remove(temp_path)
				log.warning(f"ffmpeg failed for {video_path}: {result.stderr.decode('utf-8', errors='ignore')[:200]}")
				return False
				
		except Exception as e:
			# Clean up temp file if it exists
			temp_path = video_path + '.tmp'
			if os.path.exists(temp_path):
				try:
					os.remove(temp_path)
				except:
					pass
			log.warning(f"Failed to strip metadata from video {video_path}: {type(e).__name__} - {e}")
			return False

	def strip_sensitive_exif(self, image_path):
		"""
		Strip privacy-compromising metadata from images while preserving
		essential technical metadata like orientation, color space, etc.
		
		Handles EXIF data for JPEG/TIFF and general metadata for PNG/WebP.
		
		Args:
			image_path: Path to the image file to process
			
		Returns:
			bool: True if metadata was stripped successfully, False otherwise
		"""
		if not EXIF_SUPPORT:
			return False
			
		ext = os.path.splitext(image_path)[1].lower()
		if ext not in self.IMAGE_EXTENSIONS:
			return False
			
		try:
			img = Image.open(image_path)
			
			# For PNG and WebP, we strip all metadata by not passing any
			# For JPEG/TIFF, we selectively preserve safe EXIF data
			if ext in {'.png', '.webp', '.heic', '.heif'}:
				# These formats store metadata differently (PNG chunks, XMP, etc.)
				# Safest approach: save without any metadata
				# PNG and WebP orientation is typically handled in the image data itself
				
				# Preserve ICC color profile if present (important for color accuracy)
				icc_profile = img.info.get('icc_profile')
				
				save_kwargs = {}
				if icc_profile:
					save_kwargs['icc_profile'] = icc_profile
				
				if ext == '.png':
					save_kwargs['optimize'] = True
				elif ext == '.webp':
					save_kwargs['quality'] = 95
					save_kwargs['method'] = 6
				
				img.save(image_path, **save_kwargs)
				log.debug(f"Stripped metadata from {image_path}")
				return True
			
			elif ext in {'.jpg', '.jpeg', '.tiff', '.tif'}:
				# Check if image has EXIF data
				if 'exif' not in img.info:
					log.debug(f"No EXIF data found in {image_path}")
					return False
					
				exif_dict = piexif.load(img.info['exif'])
				
				# Create a new minimal EXIF with only safe tags
				# Note: We initialize GPS as empty dict, not to keep it, but because
				# piexif.dump() requires all standard IFD keys to be present
				safe_exif = {
					'0th': {},
					'Exif': {},
					'GPS': {},      # Empty - removes ALL GPS data
					'Interop': {},
					'1st': {},
					'thumbnail': None
				}
				
				# Preserve orientation (critical for display)
				if piexif.ImageIFD.Orientation in exif_dict['0th']:
					safe_exif['0th'][piexif.ImageIFD.Orientation] = exif_dict['0th'][piexif.ImageIFD.Orientation]
				
				# Preserve color space information
				if piexif.ExifIFD.ColorSpace in exif_dict['Exif']:
					safe_exif['Exif'][piexif.ExifIFD.ColorSpace] = exif_dict['Exif'][piexif.ExifIFD.ColorSpace]
				
				# Preserve pixel dimensions
				if piexif.ExifIFD.PixelXDimension in exif_dict['Exif']:
					safe_exif['Exif'][piexif.ExifIFD.PixelXDimension] = exif_dict['Exif'][piexif.ExifIFD.PixelXDimension]
				if piexif.ExifIFD.PixelYDimension in exif_dict['Exif']:
					safe_exif['Exif'][piexif.ExifIFD.PixelYDimension] = exif_dict['Exif'][piexif.ExifIFD.PixelYDimension]
				
				# Preserve resolution information (DPI)
				if piexif.ImageIFD.XResolution in exif_dict['0th']:
					safe_exif['0th'][piexif.ImageIFD.XResolution] = exif_dict['0th'][piexif.ImageIFD.XResolution]
				if piexif.ImageIFD.YResolution in exif_dict['0th']:
					safe_exif['0th'][piexif.ImageIFD.YResolution] = exif_dict['0th'][piexif.ImageIFD.YResolution]
				if piexif.ImageIFD.ResolutionUnit in exif_dict['0th']:
					safe_exif['0th'][piexif.ImageIFD.ResolutionUnit] = exif_dict['0th'][piexif.ImageIFD.ResolutionUnit]
				
				# Create new EXIF bytes
				exif_bytes = piexif.dump(safe_exif)
				
				# Preserve ICC color profile if present
				icc_profile = img.info.get('icc_profile')
				save_kwargs = {'exif': exif_bytes, 'quality': 95}
				if icc_profile:
					save_kwargs['icc_profile'] = icc_profile
				
				# Save the image with stripped EXIF
				img.save(image_path, **save_kwargs)
				
				log.debug(f"Stripped sensitive EXIF from {image_path}")
				return True
			
			return False
			
		except Exception as e:
			log.warning(f"Failed to strip metadata from {image_path}: {type(e).__name__} - {e}")
			return False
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
						html_content = f.read()
						soup = BeautifulSoup(html_content, 'html.parser')
					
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

					# Search for file references in JavaScript code
					# This catches files referenced in <script> tags or inline JavaScript
					# Pattern matches anything that looks like a local path in quotes
					# Validate against our media_map to filter false positives
					script_pattern = r'["\']([^"\']*[./][^"\']*)["\']'
					
					script_matches = re.finditer(script_pattern, html_content)
					
					for match in script_matches:
						link = match.group(1)
						
						# Skip empty strings and obvious non-paths
						if not link or len(link) < 2:
							continue
						
						# Skip external URLs and data URIs
						if link.startswith(('http://', 'https://', '//', 'data:', 'blob:', 'mailto:', '#')):
							continue
						
						# Skip if it doesn't contain a file extension (simple heuristic)
						if '.' not in link.split('/')[-1]:
							continue
						
						# Decode URL-encoded characters
						clean_link = unquote(urlparse(link).path)
						
						# Handle absolute paths (starting with /) as relative to site root
						if clean_link.startswith('/'):
							# Strip leading slash and resolve from site_dir
							clean_link = clean_link.lstrip('/')
							abs_dest_path = os.path.normpath(
								os.path.join(site_dir, clean_link)
							)
						else:
							# Resolve relative paths from the HTML file's directory
							abs_dest_path = os.path.normpath(
								os.path.join(html_dir, clean_link)
							)
						
						# Check if this path is inside the site_dir
						if not abs_dest_path.startswith(site_dir):
							continue
							
						# Get the path relative to the site_dir
						relative_dest_path = os.path.relpath(
							abs_dest_path, site_dir
						)
						
						# Normalize to forward slashes
						relative_dest_path = relative_dest_path.replace('\\', '/')
						
						# Only add if this path is actually in our media map
						if relative_dest_path in self.media_map:
							required_paths.add(relative_dest_path)

				except Exception as e:
					log.warning(f"Error parsing HTML file {html_file_path}: {e}")

		# Now, copy only the files that are in both
		# self.media_map AND required_paths
		
		copied_count = 0
		exif_stripped_count = 0
		video_stripped_count = 0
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
					
					# Get file extension to determine processing type
					ext = os.path.splitext(dest)[1].lower()
					
					# Strip metadata based on file type
					if ext in self.IMAGE_EXTENSIONS:
						if self.strip_sensitive_exif(dest):
							exif_stripped_count += 1
					elif ext in self.VIDEO_EXTENSIONS:
						if self.strip_video_metadata(dest):
							video_stripped_count += 1
						
				except Exception as e:
					# Log the full error, including the exception type
					log.error(f"Failed to copy {src} to {dest}: {type(e).__name__} - {e}")

		total_intercepted = len(self.media_files)
		total_stripped = exif_stripped_count + video_stripped_count
		log.info(f"--- Selective Copy Report ---")
		log.info(f"Total media files found:   {total_intercepted}")
		log.info(f"Media files copied:        {copied_count}")
		log.info(f"Image metadata stripped:   {exif_stripped_count}")
		log.info(f"Video metadata stripped:   {video_stripped_count}")
		log.info(f"Total metadata stripped:   {total_stripped}")
		log.info(f"Media files skipped:       {total_intercepted - copied_count}")
		log.info(f"-------------------------------")